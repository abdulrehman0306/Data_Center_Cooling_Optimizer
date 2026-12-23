"""Checks the saving on the live plant, with all sequences and delays.

The year runs use steady states in steps of 15 minutes. Here the baseline and the
optimizer control the live plant through the full Python copy of the PLC, in
steps of 5 seconds. Both send their setpoints in the same way.
"""

import pandas as pd

import settings
from control.baseline import BaselineState, baseline_step, free_cooling_limits_c
from control.closed_loop import ClosedLoop
from control.plc_rules import PlantControl
from optimizer.forecast import Forecast
from optimizer.planner import Planner

STEP_S = 5.0
WARM_UP_STEPS = 8       # 2 hours before the energy is counted


def run_live_day(inputs, controller):
    """Run one controller ("baseline" or "optimizer") on the live plant.

    inputs: rows of 15 minutes, the first 2 hours are only for the start.
    Returns a dictionary with energy in kWh and the highest inlet temperature.
    """
    loop = ClosedLoop(PlantControl(), inputs["it_load_kw"].iloc[0], inputs["wet_bulb_c"].iloc[0])
    loop.operator.bRemote = True
    state = BaselineState()
    limits_c = free_cooling_limits_c(settings.BASELINE_CHW_SUPPLY_C, 1050)
    if controller == "optimizer":
        planner = Planner()
        forecast = Forecast(inputs, with_error=True)
    energy_kwh = 0.0
    starts = 0
    tank_start_kwh = 0.0
    highest_inlet_c = 0.0

    # The last day of the table is only there for the forecast.
    for step, now in enumerate(inputs.iloc[:-96].itertuples()):
        if controller == "baseline":
            state = baseline_step(state, now.temp_c, now.it_load_kw, limits_c, settings.TIME_STEP_H)
            supply_c, chillers, free_cooling, tank_flow = (
                settings.BASELINE_CHW_SUPPLY_C, state.chillers_on, state.free_cooling_on, 0.0)
        else:
            wet_bulbs, loads = forecast.at(step)
            before = loop.optimizer.nChillers
            plan = planner.plan(wet_bulbs, loads, loop.plant.tank, before,
                                loop.optimizer.bFreeCooling, loop.outputs.fChwSetpointC or 10.0)
            supply_c, tank_flow = plan.supply_c[0], plan.tank_flow[0]
            chillers, free_cooling = int(plan.chillers[0]), bool(plan.free_cooling[0])
        loop.optimizer.fChwSetpointC = supply_c
        loop.optimizer.nChillers = chillers
        loop.optimizer.bFreeCooling = free_cooling
        loop.optimizer.fTankFlowM3h = tank_flow

        loop.plant.wet_bulb_c = now.wet_bulb_c
        loop.plant.it_load_kw = now.it_load_kw
        if step == WARM_UP_STEPS:
            tank_start_kwh = loop.plant.tank.heat_content_kwh()
        for _ in range(int(settings.TIME_STEP_H * 3600 / STEP_S)):
            running_before = loop.chillers_running() if loop.status else []
            loop.step(STEP_S)
            if step >= WARM_UP_STEPS:
                energy_kwh += loop.plant.cooling_power_kw(loop.outputs) * STEP_S / 3600
                starts += len(set(loop.chillers_running()) - set(running_before))
                highest_inlet_c = max(highest_inlet_c, loop.plant.server_inlet_c)
    return {
        "cooling_kwh": energy_kwh,
        "chiller_starts": starts,
        "highest_server_inlet_c": highest_inlet_c,
        "tank_heat_change_kwh": loop.plant.tank.heat_content_kwh() - tank_start_kwh,
    }


def day_inputs(year, date):
    """2 hours before the day, the day, and the next day for the forecast."""
    start = pd.Timestamp(date, tz="UTC") - pd.Timedelta(hours=2)
    return year.loc[start:].iloc[:WARM_UP_STEPS + 96 + 96]
