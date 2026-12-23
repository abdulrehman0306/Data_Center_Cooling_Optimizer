"""How much of the cooling could the tower do without a chiller?"""

import numpy as np

import settings


def free_cooling_water_temp_c(wet_bulb_c):
    """Coldest chilled water in C that the tower and heat exchanger can make."""
    return wet_bulb_c + settings.TOWER_APPROACH_K + settings.HEAT_EXCHANGER_APPROACH_K


def free_cooling_mode(wet_bulb_c, chw_supply_temp_c):
    """Return "full", "partial" or "none" for every hour.

    full:    the tower alone reaches the chilled water supply temperature
    partial: the tower cools the warm return water a bit, a chiller does the rest
    none:    the tower water is warmer than the return water and cannot help
    """
    water_temp_c = free_cooling_water_temp_c(np.asarray(wet_bulb_c))
    return_temp_c = chw_supply_temp_c + settings.CHW_DELTA_T_K
    mode = np.where(water_temp_c < return_temp_c, "partial", "none")
    return np.where(water_temp_c <= chw_supply_temp_c, "full", mode)
