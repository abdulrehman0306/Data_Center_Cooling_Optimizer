"""Runs a control over the weather year and sums up the energy.

The optimizer will use the same functions, so both are compared in the same way.
"""

import pandas as pd

import settings
from control.baseline import BaselineState, baseline_step, free_cooling_limits_c
from inputs.it_load import it_load_kw
from inputs.weather import load_weather
from plant.plant import other_loads_kw, plant_step

POWER_COLUMNS = [
    "chiller_power_kw", "chw_pump_power_kw", "cw_pump_power_kw",
    "tower_fan_power_kw", "hall_fan_power_kw",
]


def year_inputs(step_h=settings.TIME_STEP_H, weather_year=settings.WEATHER_YEAR):
    """Weather and IT load for each time step. Hourly values joined by lines."""
    weather = load_weather(weather_year)[["temp_c", "wet_bulb_c"]]
    # The last hour of the year has no next value, its own value is kept.
    end = weather.index[-1] + pd.Timedelta(hours=1 - step_h)
    times = pd.date_range(weather.index[0], end, freq=pd.Timedelta(hours=step_h))
    inputs = weather.reindex(times).interpolate("linear").ffill()
    inputs["it_load_kw"] = it_load_kw(inputs.index)
    return inputs


def run_baseline(inputs, chw_supply_c=settings.BASELINE_CHW_SUPPLY_C, step_h=settings.TIME_STEP_H,
                 fan_sensitivity=0.0):
    """Simulate the baseline. Returns one row per time step and the free cooling limits."""
    limits_c = free_cooling_limits_c(chw_supply_c, inputs["it_load_kw"].max())
    state = BaselineState()
    rows = []
    for row in inputs.itertuples():
        state = baseline_step(state, row.temp_c, row.it_load_kw, limits_c, step_h)
        result = plant_step(row.it_load_kw, row.wet_bulb_c, chw_supply_c,
                            state.chillers_on, state.free_cooling_on,
                            fan_sensitivity=fan_sensitivity)
        result["chillers_on"] = state.chillers_on
        result["free_cooling_on"] = state.free_cooling_on
        rows.append(result)
    return pd.DataFrame(rows, index=inputs.index).join(inputs), limits_c


def summary(year, step_h=settings.TIME_STEP_H):
    """Yearly key numbers. Energies in MWh.

    it_mwh is what the meter of the servers shows. It includes the extra power of
    the server fans, server_fan_extra_mwh. Results of Stages 3 to 9 have none.
    """
    to_mwh = step_h / 1000.0
    it_power_kw = year["it_load_kw"]
    if "server_fan_extra_kw" in year:
        it_power_kw = it_power_kw + year["server_fan_extra_kw"]
    it_mwh = it_power_kw.sum() * to_mwh
    cooling_mwh = year["cooling_power_kw"].sum() * to_mwh
    other_mwh = other_loads_kw(it_power_kw).sum() * to_mwh
    numbers = {"it_mwh": it_mwh, "cooling_mwh": cooling_mwh, "other_mwh": other_mwh}
    for column in POWER_COLUMNS:
        numbers[column.replace("_power_kw", "_mwh")] = year[column].sum() * to_mwh
    numbers["server_fan_extra_mwh"] = it_mwh - year["it_load_kw"].sum() * to_mwh
    numbers["total_mwh"] = it_mwh + cooling_mwh + other_mwh
    numbers["yearly_pue"] = numbers["total_mwh"] / it_mwh
    numbers["free_cooling_hours"] = year["free_cooling_on"].sum() * step_h
    numbers["highest_server_inlet_c"] = year["server_inlet_c"].max()
    numbers["largest_missing_cooling_kw"] = year["missing_cooling_kw"].max()
    numbers["mode_changes"] = int((year["free_cooling_on"].astype(int).diff().abs() > 0).sum())
    return pd.Series(numbers)
