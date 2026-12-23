# Data Center Cooling Optimizer

Work in progress. The goal is a simulated chilled water cooling plant for a data center, controlled by a Beckhoff TwinCAT 3 PLC program, with a Python optimizer that plans the cooling ahead.

## Stage 1: first PLC program and Python link

- `twincat/`: the TwinCAT project. One pump with start, stop, run feedback, two latched trips with reset, and a run-hours counter. The drive and motor are simulated in the PLC for now.
- `plc_link/pump.py`: reads and writes the PLC variables from Python over ADS.
- `pump_demo.py`: starts, trips, resets and stops the pump from Python.
- `tests/`: tests that run on the TwinCAT runtime.

The PLC program runs in the TwinCAT 3 Usermode Runtime (TC1700). It runs the same PLC code as the real-time runtime, but Windows can delay a cycle, so the timing is not guaranteed. The real-time runtime cannot be used on a computer where Hyper-V features (WSL 2, Docker Desktop) are on.

### How to run it

You need Windows, Python and TwinCAT 3.1 Build 4026 with these packages: `TwinCAT.Standard.XAE` and `TC170x.UsermodeRuntime.XAR`.

1. Install the Python packages: `pip install -r requirements.txt`
2. Open `twincat/CoolingPlant.sln` and create the 7-day trial licence under SYSTEM > License.
3. Build the program and load it into the runtime: `powershell -File twincat\build_and_load.ps1 -Load`. The script prints the AMS Net ID of the runtime.
4. Set the environment variable `TWINCAT_AMS_NET_ID` to that address.
5. Run `python pump_demo.py` or `pytest`.

## Stage 2: weather and IT load

- `inputs/download_weather.py`: downloads the weather files. No login is needed.
- `inputs/prepare_weather.py`: makes one clean weather year and calculates the wet-bulb temperature.
- `inputs/free_cooling.py`: decides for each hour whether the cooling tower could do the cooling without a chiller.
- `inputs/it_load.py`: the assumed IT load.

### Weather data

Hourly air temperature, relative humidity and air pressure for 2025 from the station Frankfurt/Main (airport, station 1420). The values at the airport are missing for 75 of 8760 hours. Gaps of up to 3 hours (19 hours in total) are filled with a straight line. Two longer outages (56 hours) are filled with measured values of the station Frankfurt-Westend (station 1424). The column `source` in `data/weather_frankfurt_2025.csv` shows how each hour was made.

The wet-bulb temperature is calculated with the psychrometer equation of the WMO guide. DWD also publishes its own wet-bulb values, which were used only as a check: the mean difference is -0.02 K and the largest is 0.30 K.

![Air and wet-bulb temperature](results/stage2/weather_year.png)

### Free cooling hours

In free cooling the cooling tower cools the chilled water through a heat exchanger and the chillers stay off. The tower water can never be colder than the wet-bulb temperature.

Assumptions: the tower water stays 4 K above the wet-bulb temperature, the heat exchanger needs another 2 K, and the chilled water returns 6 K warmer than it was supplied.

| Chilled water supply | Full free cooling | Partial | None |
|---|---|---|---|
| 8 °C | 1459 h | 2317 h | 4984 h |
| 12 °C | 2917 h | 2914 h | 2929 h |
| 16 °C | 4877 h | 2814 h | 1069 h |
| 20 °C | 6751 h | 1919 h | 90 h |

![Free cooling hours](results/stage2/free_cooling_hours.png)

These are only temperature limits. Whether the server hall can be cooled with water this warm is part of the plant model in Stage 3.

### IT load (assumption)

There is no public measured load for a whole data center hall. The load here is an assumption: 1000 kW nominal, 5 % higher in the afternoon and 5 % lower at night, and 5 % lower at the weekend.

### How to run it

The prepared weather year is in the repository, so the first two commands are only needed to make it again.

1. `python -m inputs.download_weather`
2. `python -m inputs.prepare_weather`
3. `python stage2_report.py`
4. `pytest tests/test_inputs.py`

## Data sources

- Weather: Deutscher Wetterdienst (DWD), [Climate Data Center](https://opendata.dwd.de/climate_environment/CDC/), licence [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Changes: gaps filled and wet-bulb temperature added as described above.
- Wet-bulb formulas: World Meteorological Organization, Guide to Instruments and Methods of Observation (WMO-No. 8).
