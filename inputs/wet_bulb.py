"""Wet-bulb temperature from air temperature, humidity and pressure.

The wet-bulb temperature is what a thermometer with a wet cloth shows. Water
evaporates from the cloth and cools it. A cooling tower works the same way, so
the wet-bulb temperature is the lowest temperature its water could reach.

Formulas: WMO Guide to Instruments and Methods of Observation (WMO-No. 8),
saturation vapour pressure over water and the equation of the ventilated
psychrometer.
"""

import numpy as np


def saturation_pressure_hpa(temp_c):
    """Vapour pressure of saturated air over water in hPa."""
    return 6.112 * np.exp(17.62 * temp_c / (243.12 + temp_c))


def wet_bulb_c(temp_c, humidity_percent, pressure_hpa):
    """Return the wet-bulb temperature in C.

    Inputs: air temperature in C, relative humidity in %, air pressure in hPa.
    Numbers or arrays. The water film is treated as liquid also below 0 C,
    because the water in a running cooling tower is liquid.
    """
    temp_c = np.asarray(temp_c, dtype=float)
    vapour_pressure = humidity_percent / 100.0 * saturation_pressure_hpa(temp_c)

    # The equation cannot be solved for the wet-bulb directly. The answer lies
    # between a very low value and the air temperature, so the range is halved
    # until it is small enough.
    low = temp_c - 40.0
    high = temp_c.copy()
    for _ in range(40):
        middle = (low + high) / 2.0
        psychrometer = 6.53e-4 * (1 + 9.44e-4 * middle) * pressure_hpa
        vapour_at_middle = saturation_pressure_hpa(middle) - psychrometer * (temp_c - middle)
        too_warm = vapour_at_middle > vapour_pressure
        high = np.where(too_warm, middle, high)
        low = np.where(too_warm, low, middle)
    return (low + high) / 2.0
