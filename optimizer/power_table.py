"""Cooling power of the plant for all useful settings, calculated in advance.

The planner compares thousands of settings every 15 minutes. Asking the plant
model each time would be too slow, so the answers are stored once in a table.
"""

import hashlib
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

import settings
from plant.chiller import MIN_PART_LOAD
from plant.plant import plant_step
from plant.tank import Tank

FILE = Path(__file__).parent.parent / "data" / "power_table.npz"

WET_BULBS_C = np.arange(-12.0, 27.0, 1.0)
IT_LOADS_KW = np.array([890.0, 935.0, 980.0, 1020.0, 1060.0])
SUPPLY_TEMPS_C = np.arange(8.0, 17.0, 1.0)
# (chillers, free cooling)
MODES = [(0, True), (1, True), (2, True), (1, False), (2, False)]
TANK_FLOWS_M3_PER_H = np.array([-60.0, -30.0, -15.0, 0.0, 15.0, 30.0, 60.0])
# Discharging depends on the cold water in the tank, charging on the warm water.
COLD_TEMPS_C = np.array([8.0, 11.0, 14.0])
WARM_TEMPS_C = np.array([18.0, 22.0, 26.0])


def cooling_power_or_nan(it_load_kw, wet_bulb_c, supply_c, mode, flow, tank_temp_c):
    """Cooling power in kW, or nan when this setting is not allowed."""
    chillers, free_cooling = mode
    tank = Tank(cold_m3=100.0, cold_c=tank_temp_c, warm_c=tank_temp_c)
    try:
        r = plant_step(it_load_kw, wet_bulb_c, supply_c, chillers, free_cooling,
                       tank_flow_m3_per_h=flow, tank=tank)
    except ValueError:
        return np.nan       # the hall takes less water than the tank gives
    too_little_cooling = r["missing_cooling_kw"] > 0.5
    too_warm = r["server_inlet_c"] > settings.PLAN_INLET_LIMIT_C
    # The curves allow more than the rated capacity in cool weather. The
    # baseline does not use that, so the optimizer may not use it either.
    overloaded = r["chiller_cooling_kw"] > chillers * settings.CHILLER_RATED_KW
    # A chiller that runs must have real work, else it would switch on and off.
    idle = chillers > 0 and r["chiller_cooling_kw"] < chillers * MIN_PART_LOAD * settings.CHILLER_RATED_KW
    if too_little_cooling or too_warm or overloaded or idle:
        return np.nan
    return r["cooling_power_kw"]


def table_for_wet_bulb(wet_bulb_c):
    """Array [load, supply, mode, tank flow, tank temperature] in kW."""
    shape = (len(IT_LOADS_KW), len(SUPPLY_TEMPS_C), len(MODES), len(TANK_FLOWS_M3_PER_H), len(COLD_TEMPS_C))
    table = np.empty(shape)
    for load, s, m, f in np.ndindex(shape[:4]):
        flow = TANK_FLOWS_M3_PER_H[f]
        point = (IT_LOADS_KW[load], wet_bulb_c, SUPPLY_TEMPS_C[s], MODES[m], flow)
        if flow == 0:
            table[load, s, m, f, :] = cooling_power_or_nan(*point, 10.0)
        else:
            temps = COLD_TEMPS_C if flow < 0 else WARM_TEMPS_C
            for i, temp_c in enumerate(temps):
                table[load, s, m, f, i] = cooling_power_or_nan(*point, temp_c)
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
            return saved["table"]
    table = calculate_table()
    np.savez_compressed(FILE, table=table, version=version)
    return table


def _position(grid, values):
    """Index of the grid point below each value and the share of the next one."""
    values = np.clip(values, grid[0], grid[-1])
    i = np.clip(np.searchsorted(grid, values, side="right") - 1, 0, len(grid) - 2)
    return i, (values - grid[i]) / (grid[i + 1] - grid[i])


def _between(low, high, share):
    """Straight line. At a table point the next point does not matter."""
    return np.where(share == 0, low, low * (1 - share) + high * share)


def power_for_periods(table, wet_bulbs_c, it_loads_kw, cold_c, warm_c):
    """Power in kW for each period: [period, supply, mode, tank flow].

    Straight lines between the table points. If a neighbour point is not
    allowed, the result is nan too, so the plan stays on the safe side.
    """
    # Tank temperature first: cold water for discharging, warm for charging.
    c, c_share = _position(COLD_TEMPS_C, cold_c)
    h, h_share = _position(WARM_TEMPS_C, warm_c)
    discharge = _between(table[..., c], table[..., c + 1], c_share)
    charge = _between(table[..., h], table[..., h + 1], h_share)
    by_flow = np.where(TANK_FLOWS_M3_PER_H < 0, discharge, charge)

    w, w_share = _position(WET_BULBS_C, np.asarray(wet_bulbs_c))
    n, n_share = _position(IT_LOADS_KW, np.asarray(it_loads_kw))
    w_share = w_share[:, None, None, None]
    n_share = n_share[:, None, None, None]
    low = _between(by_flow[w, n], by_flow[w, n + 1], n_share)
    high = _between(by_flow[w + 1, n], by_flow[w + 1, n + 1], n_share)
    return _between(low, high, w_share)
