"""Cooling power of the plant for all useful settings, calculated in advance.

The planner compares thousands of settings every 15 minutes. Asking the plant
model each time would be too slow, so the answers are stored once in a table.

The table is made without extra server power in warm air. For the plant this
extra power is the same as a little more IT load, so it is added when the table
is read. One table is then enough for all assumptions about the server fans.
"""

import hashlib
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np

import settings
from plant.chiller import MIN_PART_LOAD
from plant.hall import hall_heat_kw, steady_inlet_c
from plant.plant import hall_water, plant_step
from plant.tank import Tank

FILE = Path(__file__).parent.parent / "data" / "power_table.npz"

WET_BULBS_C = np.arange(-12.0, 27.0, 1.0)
IT_LOADS_KW = np.array([890.0, 935.0, 980.0, 1020.0, 1060.0])
INLET_SETPOINTS_C = np.array(settings.PLAN_INLET_SETPOINTS_C)
SUPPLY_TEMPS_C = np.arange(8.0, 17.0, 1.0)
# (chillers, free cooling)
MODES = [(0, True), (1, True), (2, True), (1, False), (2, False)]
TANK_FLOWS_M3_PER_H = np.array([-60.0, -30.0, -15.0, 0.0, 15.0, 30.0, 60.0])
# Discharging depends on the cold water in the tank, charging on the warm water.
COLD_TEMPS_C = np.array([8.0, 11.0, 14.0])
WARM_TEMPS_C = np.array([18.0, 22.0, 26.0])


# The setpoint of 26 C is also the limit. It is reached by trying, so the result
# can be a very small step above it.
INLET_TOLERANCE_K = 0.001


@dataclass
class PowerTable:
    cooling_kw: np.ndarray  # [wet-bulb, load, inlet setpoint, supply, mode, tank flow, tank temperature]
    inlet_c: np.ndarray     # [load, inlet setpoint, supply, tank flow, tank temperature]


def inlet_or_nan(it_load_kw, setpoint_c, supply_c, flow, tank_temp_c):
    """Server inlet temperature in C. It can be warmer than the setpoint."""
    heat_kw = hall_heat_kw(it_load_kw)
    try:
        hall_supply_c, hall_flow = hall_water(heat_kw, supply_c, max(-flow, 0.0), tank_temp_c, setpoint_c)
    except ValueError:
        return np.nan       # the hall takes less water than the tank gives
    return steady_inlet_c(heat_kw, hall_supply_c, hall_flow)


def tank_temps_c(flow):
    """The tank temperatures of the table that belong to this tank flow."""
    if flow == 0:
        return np.array([10.0])     # the tank does not matter
    return COLD_TEMPS_C if flow < 0 else WARM_TEMPS_C


def inlet_table():
    """Array [load, inlet setpoint, supply, tank flow, tank temperature] in C."""
    shape = (len(IT_LOADS_KW), len(INLET_SETPOINTS_C), len(SUPPLY_TEMPS_C),
             len(TANK_FLOWS_M3_PER_H), len(COLD_TEMPS_C))
    table = np.empty(shape)
    for load, i, s, f in np.ndindex(shape[:4]):
        flow = TANK_FLOWS_M3_PER_H[f]
        table[load, i, s, f, :] = [
            inlet_or_nan(IT_LOADS_KW[load], INLET_SETPOINTS_C[i], SUPPLY_TEMPS_C[s], flow, temp_c)
            for temp_c in tank_temps_c(flow)]
    return table


def cooling_power_or_nan(it_load_kw, wet_bulb_c, setpoint_c, supply_c, mode, flow, tank_temp_c):
    """Cooling power in kW, or nan when this setting is not allowed."""
    chillers, free_cooling = mode
    tank = Tank(cold_m3=100.0, cold_c=tank_temp_c, warm_c=tank_temp_c)
    try:
        r = plant_step(it_load_kw, wet_bulb_c, supply_c, chillers, free_cooling,
                       tank_flow_m3_per_h=flow, tank=tank, inlet_setpoint_c=setpoint_c)
    except ValueError:
        return np.nan       # the hall takes less water than the tank gives
    too_little_cooling = r["missing_cooling_kw"] > 0.5
    too_warm = r["server_inlet_c"] > settings.PLAN_INLET_LIMIT_C + INLET_TOLERANCE_K
    # The curves allow more than the rated capacity in cool weather. The
    # baseline does not use that, so the optimizer may not use it either.
    overloaded = r["chiller_cooling_kw"] > chillers * settings.CHILLER_RATED_KW
    # A chiller that runs must have real work, else it would switch on and off.
    idle = chillers > 0 and r["chiller_cooling_kw"] < chillers * MIN_PART_LOAD * settings.CHILLER_RATED_KW
    if too_little_cooling or too_warm or overloaded or idle:
        return np.nan
    return r["cooling_power_kw"]


def table_for_wet_bulb(wet_bulb_c):
    """Array [load, inlet setpoint, supply, mode, tank flow, tank temperature] in kW."""
    shape = (len(IT_LOADS_KW), len(INLET_SETPOINTS_C), len(SUPPLY_TEMPS_C), len(MODES),
             len(TANK_FLOWS_M3_PER_H), len(COLD_TEMPS_C))
    table = np.empty(shape)
    inlet_c = inlet_table()
    for load, i, s, m, f in np.ndindex(shape[:5]):
        # With very cold or very warm water the pumps are at their limit. Then the
        # next setpoint gives the same hall, and so the same power.
        if i > 0 and np.array_equal(inlet_c[load, i, s, f], inlet_c[load, i - 1, s, f]):
            table[load, i, s, m, f] = table[load, i - 1, s, m, f]
            continue
        flow = TANK_FLOWS_M3_PER_H[f]
        table[load, i, s, m, f, :] = [
            cooling_power_or_nan(IT_LOADS_KW[load], wet_bulb_c, INLET_SETPOINTS_C[i], SUPPLY_TEMPS_C[s],
                                 MODES[m], flow, temp_c)
            for temp_c in tank_temps_c(flow)]
    return table


def calculate_table():
    """All wet-bulb temperatures. Three processes share the work."""
    with ProcessPoolExecutor(max_workers=3) as pool:
        return np.stack(list(pool.map(table_for_wet_bulb, WET_BULBS_C)))


def model_version():
    """Changes when the plant model, the settings or this file change."""
    root = Path(__file__).parent.parent
    # live.py is not used for the table.
    plant_files = [f for f in sorted((root / "plant").glob("*.py")) if f.name != "live.py"]
    files = [root / "settings.py", Path(__file__)] + plant_files
    text = b"".join(f.read_bytes() for f in files)
    return hashlib.sha256(text).hexdigest()


def load_table():
    """Read the table, or calculate it when it is missing or out of date."""
    version = model_version()
    if FILE.exists():
        saved = np.load(FILE)
        if str(saved["version"]) == version:
            return PowerTable(saved["cooling_kw"], saved["inlet_c"])
    table = PowerTable(calculate_table(), inlet_table())
    np.savez_compressed(FILE, cooling_kw=table.cooling_kw, inlet_c=table.inlet_c, version=version)
    return table


def _position(grid, values):
    """Index of the grid point below each value and the share of the next one."""
    values = np.clip(values, grid[0], grid[-1])
    i = np.clip(np.searchsorted(grid, values, side="right") - 1, 0, len(grid) - 2)
    return i, (values - grid[i]) / (grid[i + 1] - grid[i])


def _between(low, high, share):
    """Straight line. At a table point the next point does not matter."""
    return np.where(share == 0, low, low * (1 - share) + high * share)


def by_tank_flow(table, cold_c, warm_c):
    """Pick the tank temperature: cold water for discharging, warm for charging."""
    c, c_share = _position(COLD_TEMPS_C, cold_c)
    h, h_share = _position(WARM_TEMPS_C, warm_c)
    discharge = _between(table[..., c], table[..., c + 1], c_share)
    charge = _between(table[..., h], table[..., h + 1], h_share)
    return np.where(TANK_FLOWS_M3_PER_H < 0, discharge, charge)


def power_for_periods(table, wet_bulbs_c, it_loads_kw, cold_c, warm_c, fan_sensitivity=0.0):
    """Cooling power and extra server power in kW for each period.

    Both are arrays [period, inlet setpoint, supply, mode, tank flow]. Straight
    lines between the table points. If a neighbour point is not allowed, the
    result is nan too, so the plan stays on the safe side.
    fan_sensitivity: extra server power per degree, see plant/servers.py.
    """
    cooling = by_tank_flow(table.cooling_kw, cold_c, warm_c)
    inlet = by_tank_flow(table.inlet_c, cold_c, warm_c)

    w, w_share = _position(WET_BULBS_C, np.asarray(wet_bulbs_c))
    n, n_share = _position(IT_LOADS_KW, np.asarray(it_loads_kw))
    w_share = w_share[:, None, None, None, None]
    n_share = n_share[:, None, None, None]

    # Extra server power, the same for all modes. If the pumps are at their limit,
    # the extra power warms the air, and this needs again a little more power:
    # extra = kw_per_k x (degrees + k_per_kw x extra), solved for extra.
    load_step_kw = (IT_LOADS_KW[n + 1] - IT_LOADS_KW[n])[:, None, None, None]
    inlet_c = _between(inlet[n], inlet[n + 1], n_share)
    k_per_kw = (inlet[n + 1] - inlet[n]) / load_step_kw
    kw_per_k = np.asarray(it_loads_kw, dtype=float)[:, None, None, None] * fan_sensitivity
    degrees_above = np.maximum(inlet_c - settings.SERVER_FAN_THRESHOLD_C, 0.0)
    extra_kw = kw_per_k * degrees_above / (1 - kw_per_k * k_per_kw)

    # The extra power is heat like more IT load, so the plant works at a point a
    # little further along the load axis.
    n_share = (n_share + extra_kw / load_step_kw)[:, :, :, None, :]
    low = _between(cooling[w, n], cooling[w, n + 1], n_share)
    high = _between(cooling[w + 1, n], cooling[w + 1, n + 1], n_share)
    cooling_kw = _between(low, high, w_share)
    return cooling_kw, np.broadcast_to(extra_kw[:, :, :, None, :], cooling_kw.shape)
