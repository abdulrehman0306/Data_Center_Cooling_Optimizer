"""Make clean weather years from the DWD files.

Run: python -m inputs.prepare_weather         (after inputs.download_weather)
     python -m inputs.prepare_weather 2024    another year, for the independent test
"""

import sys
import zipfile
from pathlib import Path

import pandas as pd

import settings
from inputs.weather import weather_file
from inputs.wet_bulb import wet_bulb_c

RAW_FOLDER = Path("data/raw")
LONGEST_INTERPOLATED_GAP_H = 3


def read_dwd(name_start, year):
    """Read one DWD zip file and return the rows of the weather year (UTC)."""
    zip_path = next(RAW_FOLDER.glob(name_start + "_*.zip"))
    with zipfile.ZipFile(zip_path) as archive:
        data_name = next(n for n in archive.namelist() if n.startswith("produkt"))
        with archive.open(data_name) as file:
            # DWD writes -999 for a missing value.
            table = pd.read_csv(file, sep=";", skipinitialspace=True, na_values=[-999])
    table.columns = table.columns.str.strip()
    table["time_utc"] = pd.to_datetime(table["MESS_DATUM"].astype(str), format="%Y%m%d%H", utc=True)
    table = table[table["time_utc"].dt.year == year]
    return table.set_index("time_utc")


def gap_lengths(missing):
    """For every hour return the length of the gap it belongs to (0 = no gap)."""
    group = (missing != missing.shift()).cumsum()
    return missing.groupby(group).transform("sum").where(missing, 0).astype(int)


def fill_gaps(temp_humidity, second_station):
    """Fill missing hours and write down how each hour was filled.

    Short gaps: straight line between the neighbours. Long gaps: measured values
    of the second station, because a straight line would lose day and night.
    """
    missing = temp_humidity.isna().any(axis=1)
    gap_h = gap_lengths(missing)
    long_gap = gap_h > LONGEST_INTERPOLATED_GAP_H

    filled = temp_humidity.copy()
    filled[long_gap] = second_station[long_gap]
    filled = filled.interpolate(method="linear", limit_direction="both")
    filled["source"] = "measured"
    filled.loc[missing & ~long_gap, "source"] = "interpolated"
    filled.loc[long_gap, "source"] = "Frankfurt-Westend"
    return filled


def main(year):
    hours = pd.date_range(
        f"{year}-01-01", f"{year}-12-31 23:00", freq="h", tz="UTC"
    )
    names = {"TT_TU": "temp_c", "RF_TU": "humidity_percent"}
    airport = read_dwd("stundenwerte_TU_01420", year)[list(names)].rename(columns=names).reindex(hours)
    westend = read_dwd("stundenwerte_TU_01424", year)[list(names)].rename(columns=names).reindex(hours)

    weather = fill_gaps(airport, westend)
    # Air pressure changes slowly and has little effect on the wet-bulb.
    pressure = read_dwd("stundenwerte_P0_01420", year)["P0"].reindex(hours)
    weather["pressure_hpa"] = pressure.interpolate(method="linear", limit_direction="both")
    weather["wet_bulb_c"] = wet_bulb_c(
        weather["temp_c"], weather["humidity_percent"], weather["pressure_hpa"]
    )

    weather.index.name = "time_utc"
    columns = ["temp_c", "humidity_percent", "pressure_hpa", "wet_bulb_c", "source"]
    weather[columns].round(2).to_csv(weather_file(year))

    print(f"{len(weather)} hours")
    print(weather["source"].value_counts().to_string())
    print(weather[columns[:4]].describe().loc[["min", "mean", "max"]].round(1).to_string())

    # DWD publishes its own wet-bulb values. They were not used above, so they
    # are an independent check of the calculation.
    dwd = read_dwd("stundenwerte_TF_01420", year)["TF_STD"].reindex(hours)
    difference = (weather["wet_bulb_c"] - dwd)[weather["source"] == "measured"].dropna()
    print(
        f"wet-bulb against DWD, {len(difference)} hours: mean difference "
        f"{difference.mean():+.2f} K, largest {difference.abs().max():.2f} K"
    )


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else settings.WEATHER_YEAR)
