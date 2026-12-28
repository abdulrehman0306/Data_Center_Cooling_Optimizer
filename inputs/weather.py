"""Read a prepared weather year."""

from pathlib import Path

import pandas as pd

import settings


def weather_file(year):
    """Path of a prepared weather year. The main year is named in the settings."""
    name = settings.WEATHER_FILE.replace(str(settings.WEATHER_YEAR), str(year))
    return Path(__file__).parent.parent / name


def load_weather(year=settings.WEATHER_YEAR):
    """Return an hourly weather year as a table with a UTC time index."""
    path = weather_file(year)
    return pd.read_csv(path, index_col="time_utc", parse_dates=True)
