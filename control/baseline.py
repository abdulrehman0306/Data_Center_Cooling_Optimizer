"""Baseline control: fixed rules as on many existing sites.

- The chilled water supply temperature never changes.
- Chillers are switched on and off by the cooling load.
- Free cooling is all or nothing. It is used only below a fixed outdoor temperature.
- The storage tank is not used.
"""

from dataclasses import dataclass

import settings
from plant.hall import hall_heat_kw
from plant.plant import plant_step
from plant.tower import bisect


def free_cooling_limits_c(chw_supply_c, highest_it_load_kw):
    """Fixed outdoor temperatures (start, stop) for free cooling.

    The site measures only the air temperature. The wet-bulb temperature is never
    higher than that, so the worst case is saturated air (fog), where both are
    equal. The plant model is asked for the warmest such air at which the tower
    can carry the highest load. The stop temperature is a margin below that, so
    free cooling is enough all the time until the plant goes back to chillers.
    """
    def cooling_missing(outdoor_c):
        r = plant_step(highest_it_load_kw, outdoor_c, chw_supply_c, 0, True)
        return r["missing_cooling_kw"] - 0.01

    stop_c = bisect(cooling_missing, -20.0, 25.0) - settings.FREE_COOLING_MARGIN_K
    return stop_c - settings.FREE_COOLING_HYSTERESIS_K, stop_c


@dataclass
class BaselineState:
    free_cooling_on: bool = False
    chillers_on: int = settings.CHILLERS_ON_DUTY
    hours_since_change: float = settings.MIN_MODE_TIME_H


def chillers_for_load(cooling_kw, chillers_on):
    """Number of chillers after comparing the load with the rated capacity."""
    n = max(chillers_on, 1)
    rated = settings.CHILLER_RATED_KW
    if cooling_kw > settings.STAGE_UP_LOAD_SHARE * rated * n:
        n += 1
    elif n > 1 and cooling_kw < settings.STAGE_DOWN_LOAD_SHARE * rated * (n - 1):
        n -= 1
    return min(n, settings.CHILLERS_ON_DUTY)


def baseline_step(state, outdoor_temp_c, it_load_kw, limits_c, step_h):
    """Decide the next mode. Returns the new state."""
    free_cooling = state.free_cooling_on
    start_c, stop_c = limits_c
    # The gap between the two temperatures stops the plant from changing back
    # and forth when the temperature stays close to the limit.
    if outdoor_temp_c < start_c:
        free_cooling = True
    elif outdoor_temp_c > stop_c:
        free_cooling = False

    chillers = 0
    if not free_cooling:
        # After free cooling the plant starts with all duty chillers, to be safe.
        before = state.chillers_on or settings.CHILLERS_ON_DUTY
        chillers = chillers_for_load(hall_heat_kw(it_load_kw), before)

    changed = (free_cooling, chillers) != (state.free_cooling_on, state.chillers_on)
    if changed and state.hours_since_change >= settings.MIN_MODE_TIME_H:
        return BaselineState(free_cooling, chillers, step_h)
    return BaselineState(state.free_cooling_on, state.chillers_on, state.hours_since_change + step_h)
