"""Runs the optimizer over the weather year, like run_baseline in year_run.py.

Same plant model, weather, load and time step as the baseline. The setpoints go
through the Python copy of the PLC limits (Setpoints in plc_rules.py). Sequences
that take seconds or minutes are simplified to steps of 15 minutes.
"""

import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pandas as pd

import settings
from control import plc_limits as limits
from control.plc_rules import Setpoints
from control.year_run import year_inputs
from optimizer.forecast import Forecast
from optimizer.planner import Planner
from plant.plant import add_site_power, plant_step
from plant.tank import Tank, possible_flow_m3_per_h, tank_step
from plc_link.plant_types import OptimizerSetpoints


def cooling_is_enough(result):
    return result["missing_cooling_kw"] <= 0.5 and result["server_inlet_c"] <= limits.INLET_WARNING_C


def run_plant(it_load_kw, wet_bulb_c, supply_c, chillers, free_cooling, tank_flow, tank, fan_sensitivity,
              inlet_setpoint_c):
    """One plant step. The tank flow is reduced when the hall takes less water."""
    for flow in (tank_flow, tank_flow / 2, 0.0):
        try:
            return plant_step(it_load_kw, wet_bulb_c, supply_c, chillers, free_cooling,
                              tank_flow_m3_per_h=flow, tank=tank,
                              fan_sensitivity=fan_sensitivity, inlet_setpoint_c=inlet_setpoint_c), flow
        except ValueError:
            continue
    raise RuntimeError("No tank flow was possible")


def run_optimizer(inputs, forecast_error, use_tank=True, seed=settings.FORECAST_SEED, steps=None,
                  fan_sensitivity=0.0, goal="cooling", choose_inlet=False):
    """Simulate the optimizer. Returns one row for each 15 minutes.

    steps: how many rows of the inputs are simulated (default all). The rows
    after that are only used for the forecast.
    fan_sensitivity: extra server power in warm air.
    goal, choose_inlet: see optimizer/planner.py. When the server inlet is fixed,
    the planner does not know about the extra server power, as in Stage 10.
    """
    step_h = settings.TIME_STEP_H
    planner = Planner(use_tank, goal, choose_inlet, fan_sensitivity if choose_inlet else 0.0)
    forecast = Forecast(inputs, forecast_error, seed)
    plc = Setpoints()
    suggestion = OptimizerSetpoints()
    tank = Tank(settings.TANK_VOLUME_M3 / 2, cold_c=10.0, warm_c=20.0)
    chillers, free_cooling = settings.CHILLERS_ON_DUTY, False
    inlet_setpoint_c = settings.SERVER_INLET_SETPOINT_C
    rows = []

    simulated = inputs.iloc[:steps]
    for step, now in enumerate(simulated.itertuples()):
        wet_bulbs, loads = forecast.at(step)
        plan = planner.plan(wet_bulbs, loads, tank, chillers, free_cooling, plc.chw_setpoint_c, inlet_setpoint_c)

        # Python suggests, the PLC checks.
        suggestion.nHeartbeat += 1
        suggestion.fChwSetpointC = plan.supply_c[0]
        suggestion.fInletSetpointC = plan.inlet_setpoint_c[0]
        suggestion.nChillers = int(plan.chillers[0])
        suggestion.bFreeCooling = bool(plan.free_cooling[0])
        suggestion.fTankFlowM3h = plan.tank_flow[0]
        cold_percent = 100 * tank.cold_m3 / settings.TANK_VOLUME_M3
        # In 15 minutes the water has followed, so it is at the old setpoint.
        plc.step(suggestion, True, True, cold_percent, plc.chw_setpoint_c, step_h * 3600)
        inlet_setpoint_c = plc.inlet_setpoint_c

        starts_free_cooling = plc.free_cooling and not free_cooling
        if starts_free_cooling:
            # The tower basin must get cold first. During this step the chillers
            # go on as before and the fan runs at full speed.
            chillers = max(chillers, 1)
            result, tank_flow = run_plant(
                now.it_load_kw, now.wet_bulb_c, plc.chw_setpoint_c, chillers, False, 0.0, tank, fan_sensitivity,
                inlet_setpoint_c)
            extra_kw = settings.TOWER_FAN_POWER_KW - result["tower_fan_power_kw"]
            result["tower_fan_power_kw"] += extra_kw
            result["cooling_power_kw"] += extra_kw
            add_site_power(result, result["it_power_kw"])
        else:
            chillers = plc.chillers if plc.free_cooling else max(plc.chillers, 1)
            wanted = possible_flow_m3_per_h(tank, plc.tank_flow, step_h)
            result, tank_flow = run_plant(
                now.it_load_kw, now.wet_bulb_c, plc.chw_setpoint_c, chillers, plc.free_cooling, wanted, tank,
                fan_sensitivity, inlet_setpoint_c)

        # The PLC adds a chiller when the cooling is too weak.
        help_needed = 0
        while not cooling_is_enough(result) and chillers < settings.CHILLERS_ON_DUTY:
            chillers += 1
            help_needed += 1
            result, tank_flow = run_plant(
                now.it_load_kw, now.wet_bulb_c, plc.chw_setpoint_c, chillers,
                plc.free_cooling and not starts_free_cooling, tank_flow, tank, fan_sensitivity,
                inlet_setpoint_c)
        free_cooling = plc.free_cooling

        tank, _ = tank_step(tank, tank_flow, plc.chw_setpoint_c, result["hall_return_c"], step_h)
        result.update(
            chillers_on=chillers,
            free_cooling_on=free_cooling and not starts_free_cooling,
            chw_supply_c=plc.chw_setpoint_c,
            inlet_setpoint_c=inlet_setpoint_c,
            tank_flow_m3_per_h=tank_flow,
            tank_cold_m3=tank.cold_m3,
            tank_heat_kwh=tank.heat_content_kwh(),
            chillers_added_by_plc=help_needed,
        )
        rows.append(result)
    return pd.DataFrame(rows, index=simulated.index).join(simulated)


DATA = Path(__file__).parent.parent / "data"
# Years without the minimum condenser water temperature (Stages 6 to 11) and with
# it are kept apart.
RUNS_WITHOUT_MINIMUM = DATA / "optimizer_runs"
RUNS_WITH_MINIMUM = DATA / "optimizer_runs_condenser_minimum"
RUNS = RUNS_WITHOUT_MINIMUM if settings.CONDENSER_SETPOINT_C is None else RUNS_WITH_MINIMUM
# The settings of run_optimizer for each scenario
SCENARIOS = {
    "perfect_forecast": dict(forecast_error=False),
    "forecast_error": dict(forecast_error=True),
    "perfect_no_tank": dict(forecast_error=False, use_tank=False),
}
for _case, _sensitivity in settings.SERVER_FAN_SENSITIVITY_PER_K.items():
    _fans = dict(forecast_error=True, fan_sensitivity=_sensitivity)
    # Stage 10: server inlet fixed at 25 C, the planner does not know the fans.
    SCENARIOS[f"server_fans_{_case}"] = _fans
    # Stage 11: the plan also chooses the server inlet temperature.
    SCENARIOS[f"lowest_cooling_{_case}"] = dict(**_fans, goal="cooling", choose_inlet=True)
    SCENARIOS[f"lowest_total_{_case}"] = dict(**_fans, goal="total", choose_inlet=True)
WARM_UP_DAYS = 2


def runs_folder(weather_year):
    """Folder of the optimizer years for one weather year."""
    return RUNS if weather_year == settings.WEATHER_YEAR else RUNS / str(weather_year)


def run_month(scenario, month, weather_year=settings.WEATHER_YEAR):
    """Simulate one month and store it, so that a stopped run can be continued.

    The months are independent, so several can be calculated at the same time.
    Each one starts two days earlier, because the tank level and the running
    chillers at its start are not known. These two days are not counted.
    """
    folder = runs_folder(weather_year)
    file = folder / f"{scenario}_{month:02d}.csv.gz"
    if file.exists():
        return
    year = year_inputs(weather_year=weather_year)
    first = max(pd.Timestamp(weather_year, month, 1, tz="UTC") - pd.Timedelta(days=WARM_UP_DAYS), year.index[0])
    in_month = year.index.month == month
    last = year.index[in_month][-1]
    inputs = year.loc[first:last + pd.Timedelta(days=1)]
    result = run_optimizer(inputs, seed=settings.FORECAST_SEED + month,
                           steps=len(year.loc[first:last]), **SCENARIOS[scenario])
    folder.mkdir(parents=True, exist_ok=True)
    result[result.index.month == month].round(5).to_csv(file)


def load_year(scenario, folder=RUNS):
    """All twelve months of one scenario."""
    files = [folder / f"{scenario}_{month:02d}.csv.gz" for month in range(1, 13)]
    return pd.concat([pd.read_csv(f, index_col=0, parse_dates=True) for f in files])


def main():
    """Calculate the scenarios named in the command line, or all.

    A year in the command line, for example 2024, takes the weather of that year.
    Files that exist are kept: delete them after a change.
    """
    years = [int(word) for word in sys.argv[1:] if word.isdigit()] or [settings.WEATHER_YEAR]
    scenarios = [word for word in sys.argv[1:] if not word.isdigit()] or list(SCENARIOS)
    tasks = [(scenario, month, year) for year in years for scenario in scenarios for month in range(1, 13)]
    with ProcessPoolExecutor(max_workers=3) as pool:
        for task in [pool.submit(run_month, *t) for t in tasks]:
            task.result()


if __name__ == "__main__":
    main()
