"""Tests of the weather data, free cooling rules and IT load. No PLC needed."""

import numpy as np
import pandas as pd
import pytest

import settings
from inputs.free_cooling import free_cooling_mode, free_cooling_water_temp_c
from inputs.it_load import it_load_kw
from inputs.prepare_weather import fill_gaps
from inputs.weather import load_weather
from inputs.wet_bulb import wet_bulb_c


HOURS = {2025: 8760, 2024: 8784}      # 2024 has a 29 February


@pytest.fixture(scope="module", params=HOURS)
def weather(request):
    return load_weather(request.param)


def test_weather_year_is_complete(weather):
    year = weather.index[0].year
    assert len(weather) == HOURS[year]
    assert weather.index[-1] == pd.Timestamp(f"{year}-12-31 23:00", tz="UTC")
    assert weather.index.is_unique
    assert not weather.isna().any().any()
    assert (weather.index.to_series().diff().dropna() == pd.Timedelta(hours=1)).all()


def test_wet_bulb_is_never_above_air_temperature(weather):
    assert (weather["wet_bulb_c"] <= weather["temp_c"] + 0.01).all()


def test_wet_bulb_of_saturated_air_is_the_air_temperature():
    assert wet_bulb_c(20.0, 100.0, 1013.0) == pytest.approx(20.0, abs=0.01)


@pytest.mark.parametrize(
    "temp_c, humidity_percent, pressure_hpa, dwd_wet_bulb_c",
    [
        (0.1, 90.3, 1014.8, -0.4),  # 2025-01-01 00 UTC
        (35.7, 20.5, 1002.9, 19.6),  # 2025-07-01 15 UTC
    ],
)
def test_wet_bulb_matches_values_published_by_dwd(
    temp_c, humidity_percent, pressure_hpa, dwd_wet_bulb_c
):
    result = wet_bulb_c(temp_c, humidity_percent, pressure_hpa)
    assert result == pytest.approx(dwd_wet_bulb_c, abs=0.15)


def test_short_gap_is_interpolated_and_long_gap_uses_second_station():
    hours = pd.date_range("2025-01-01", periods=12, freq="h", tz="UTC")
    airport = pd.DataFrame({"temp_c": np.arange(12.0), "humidity_percent": 80.0}, index=hours)
    airport.iloc[2:4] = np.nan  # 2 hours missing
    airport.iloc[6:10] = np.nan  # 4 hours missing
    second = pd.DataFrame({"temp_c": 50.0, "humidity_percent": 60.0}, index=hours)

    filled = fill_gaps(airport, second)

    assert filled["temp_c"].iloc[2:4].tolist() == [2.0, 3.0]
    assert (filled["source"].iloc[2:4] == "interpolated").all()
    assert (filled["temp_c"].iloc[6:10] == 50.0).all()
    assert (filled["source"].iloc[6:10] == "Frankfurt-Westend").all()
    assert filled["temp_c"].iloc[11] == 11.0


def test_free_cooling_limits_by_hand():
    # 4 K tower approach + 2 K heat exchanger approach: wet-bulb 6 C gives 12 C water.
    assert free_cooling_water_temp_c(6.0) == 12.0
    # Supply 12 C, return 18 C. Free cooling helps below a wet-bulb of 12 C.
    modes = free_cooling_mode([6.0, 6.1, 11.9, 12.0], chw_supply_temp_c=12.0)
    assert modes.tolist() == ["full", "partial", "partial", "none"]


def test_warmer_chilled_water_never_loses_free_cooling_hours(weather):
    full_hours = [
        (free_cooling_mode(weather["wet_bulb_c"], supply_c) == "full").sum()
        for supply_c in range(6, 22)
    ]
    assert full_hours == sorted(full_hours)


def test_it_load_peak_night_and_weekend():
    # 15:00 and 03:00 local time in summer are 13:00 and 01:00 UTC.
    times = pd.DatetimeIndex(["2025-06-04 13:00", "2025-06-04 01:00", "2025-06-07 13:00"], tz="UTC")
    peak, night, saturday_peak = it_load_kw(times)
    assert peak == pytest.approx(settings.IT_LOAD_NOMINAL_KW * 1.05)
    assert night == pytest.approx(settings.IT_LOAD_NOMINAL_KW * 0.95)
    assert saturday_peak == pytest.approx(peak * 0.95)
