"""Read the prepared weather year."""

from pathlib import Path

import pandas as pd

import settings


def load_weather():
    """Return the hourly weather year as a table with a UTC time index."""
    path = Path(__file__).parent.parent / settings.WEATHER_FILE
    return pd.read_csv(path, index_col="time_utc", parse_dates=True)
