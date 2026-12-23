"""IT load of the data center hall. ASSUMED profile, not a measurement."""

import numpy as np

import settings


def it_load_kw(times_utc):
    """Return the assumed IT load in kW for a time index in UTC.

    The load follows people, so the daily shape uses German local time.
    """
    local = times_utc.tz_convert("Europe/Berlin")
    hour = local.hour + local.minute / 60.0
    angle = 2 * np.pi * (hour - settings.IT_LOAD_PEAK_HOUR) / 24.0
    daily_factor = 1 + settings.IT_LOAD_DAILY_SWING * np.cos(angle)
    weekend_factor = np.where(local.dayofweek >= 5, settings.IT_LOAD_WEEKEND_FACTOR, 1.0)
    return settings.IT_LOAD_NOMINAL_KW * np.asarray(daily_factor) * weekend_factor
