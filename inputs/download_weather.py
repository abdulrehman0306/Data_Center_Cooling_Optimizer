"""Download the hourly weather files from the DWD Climate Data Center.

Run: python -m inputs.download_weather
No login is needed. The files go to data/raw, which is not committed.

Source: Deutscher Wetterdienst (DWD), Climate Data Center, licence CC BY 4.0.
"""

import re
import urllib.request
from pathlib import Path

BASE_URL = (
    "https://opendata.dwd.de/climate_environment/CDC/"
    "observations_germany/climate/hourly/"
)
RAW_FOLDER = Path("data/raw")

# Folder on the server and start of the file name. The end of the name holds the
# date range and changes when DWD adds a year, so it is read from the server.
FILES = [
    ("air_temperature", "stundenwerte_TU_01420"),  # Frankfurt/Main (airport)
    ("pressure", "stundenwerte_P0_01420"),
    ("moisture", "stundenwerte_TF_01420"),  # DWD's own wet-bulb, only for checking
    ("air_temperature", "stundenwerte_TU_01424"),  # Frankfurt-Westend, fills long gaps
]


def main():
    RAW_FOLDER.mkdir(parents=True, exist_ok=True)
    for folder, name_start in FILES:
        folder_url = f"{BASE_URL}{folder}/historical/"
        page = urllib.request.urlopen(folder_url, timeout=60).read().decode("latin-1")
        file_name = re.search(name_start + r"_\d+_\d+_hist\.zip", page).group()
        data = urllib.request.urlopen(folder_url + file_name, timeout=120).read()
        (RAW_FOLDER / file_name).write_bytes(data)
        print(f"{file_name}  {len(data) / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
