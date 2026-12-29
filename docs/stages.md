# Notes of each stage

The project was built in eight stages, plus a ninth one for the automatic tests, Docker and the README. From stage 10 on it is extended from low cooling energy to low total energy. This file has the details: methods, assumptions, checks and what went wrong. The short version is in the [README](../README.md).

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
3. Build the program and load it into the runtime: `powershell -ExecutionPolicy Bypass -File twincat\build_and_load.ps1 -Load`. The script prints the AMS Net ID of the runtime.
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

![Air and wet-bulb temperature](../results/stage2/weather_year.png)

### Free cooling hours

In free cooling the cooling tower cools the chilled water through a heat exchanger and the chillers stay off. The tower water can never be colder than the wet-bulb temperature.

Assumptions: the tower water stays 4 K above the wet-bulb temperature, the heat exchanger needs another 2 K, and the chilled water returns 6 K warmer than it was supplied.

| Chilled water supply | Full free cooling | Partial | None |
|---|---|---|---|
| 8 °C | 1459 h | 2317 h | 4984 h |
| 12 °C | 2917 h | 2914 h | 2929 h |
| 16 °C | 4877 h | 2814 h | 1069 h |
| 20 °C | 6751 h | 1919 h | 90 h |

![Free cooling hours](../results/stage2/free_cooling_hours.png)

These are only temperature limits. Whether the server hall can be cooled with water this warm is part of the plant model in Stage 3.

### IT load (assumption)

There is no public measured load for a whole data center hall. The load here is an assumption: 1000 kW nominal, 5 % higher in the afternoon and 5 % lower at night, and 5 % lower at the weekend.

### How to run it

The prepared weather year is in the repository, so the first two commands are only needed to make it again.

1. `python -m inputs.download_weather`
2. `python -m inputs.prepare_weather`
3. `python stage2_report.py`
4. `pytest tests/test_inputs.py`

## Stage 3: plant model

`plant/` is a simulation of the cooling plant in Python. It is a model with assumed equipment sizes, not measurements from a real plant.

- `plant/hall.py`: heat of the servers, chilled water coils and server inlet temperature.
- `plant/chiller.py`: chiller capacity and power from published curves.
- `plant/pumps.py`: pump power with the affinity laws.
- `plant/tower.py`: cooling tower with a variable speed fan.
- `plant/heat_exchange.py`: one formula used for the coils, the free cooling heat exchanger and the tower.
- `plant/tank.py`: chilled water storage tank with a cold and a warm layer.
- `plant/plant.py`: connects everything and calculates the PUE.

### Assumed plant

All sizes are in `settings.py`. The main ones:

| Part | Assumption |
|---|---|
| Chillers | 3 of 816 kW reference capacity, 2 on duty and 1 standby |
| Chilled water pumps | 2 on duty, 100 m³/h and 25 m each, VFD, lowest speed 30 % |
| Condenser water pumps | 2 on duty, 150 m³/h and 20 m each |
| Cooling tower | 1300 kW at 21 °C wet-bulb with 4 K approach, 22 kW fan with VFD |
| Free cooling heat exchanger | 1100 kW with 2 K between the cold ends |
| Hall | 50 kW fans, 15 % of the hot air flows back to the server inlets |
| Storage tank | 200 m³, at most 60 m³/h |
| Server inlet | setpoint 25 °C, limit 27 °C (ASHRAE recommended maximum) |

### Chiller

![Chiller efficiency](../results/stage3/chiller_cop.png)

COP is the cooling power divided by the electric power. The chiller is best at about 70 % load, and colder condenser water always helps.

The published curves are valid for 7.2 to 12.8 °C chilled water and 12.8 to 26.7 °C condenser water. For warmer chilled water the model keeps the value at 12.8 °C, so it probably shows slightly too much chiller power there.

### Cooling tower

![Tower approach](../results/stage3/tower_approach.png)

Stage 2 used a fixed approach of 4 K. In the plant model the approach gets larger in cold weather, because cold air can take up less water vapour. The free cooling hours of Stage 2 are therefore too optimistic: at 12 °C supply the plant model needs no chiller in 2139 hours, the Stage 2 estimate was 2917 hours.

### Chilled water temperature

![Power and inlet temperature](../results/stage3/supply_temperature.png)

Warmer chilled water saves chiller power and gives more free cooling, but the pumps must move more water. Above about 14.5 °C the pumps are at full speed and the server inlet gets warmer. At about 16.5 °C it reaches the 27 °C limit.

### PUE used in this project

PUE = (IT + cooling + other loads) / IT

- Cooling: chillers, chilled water pumps, condenser water pumps, tower fan and hall fans.
- Other loads (assumption): 8 % of the IT load, made of 5 % UPS losses, 2 % transformer and distribution losses and 1 % lighting.

The real PUE is measured as energy over a year (ISO/IEC 30134-2). The model gives a value for each hour, and the yearly value is calculated from the sums of energy.

### Checks

- Chiller, pump, heat exchanger, tank, hall warm-up and PUE are compared with hand calculations or energy balances in `tests/test_plant.py`.
- Over all 8760 hours of the weather year at 12 °C supply, 9689.6 MWh go into the tower water and 9689.6 MWh leave through the tower. No hour has missing cooling.

### What the model leaves out

- Each time step is a steady state. Only the hall temperature and the tank have a memory.
- The hall has one mixed inlet temperature, no hot spots.
- The chiller curves do not depend on the chilled water flow. A bypass keeps at least 31.5 m³/h through each running chiller (assumption: half of the flow in the data set). A largest flow is not checked. At low supply temperatures the hall takes little water and its return water is up to 15 K warmer than the supply.
- The heat of UPS and transformers is not cooled by this plant.
- Water use and frost protection of the tower are not modelled.

### How to run it

1. `python stage3_report.py`
2. `pytest tests/test_plant.py`

## Stage 4: baseline control over a full year

The baseline is the simple control that the optimizer is compared with. It runs on the same plant model, with the same weather, IT load and server inlet limit. `control/baseline.py` contains the rules and `control/year_run.py` runs the year in steps of 15 minutes. The hourly weather values are joined with straight lines.

### Rules (assumptions)

- Chilled water supply: always 10 °C, the temperature the hall coils are chosen for.
- Chillers: the next one starts above 90 % of the rated capacity of the running ones. One stops when the others would stay below 80 %.
- Free cooling: all or nothing. It starts below -2.0 °C outdoor temperature and stops above 0.0 °C.
- Tower water: 20 °C when the chillers run. The storage tank is not used.

The two free cooling temperatures are not guessed. They are calculated from the plant model for the worst case: the highest load of the year and saturated air. A site that measures only the air temperature must plan for this case.

### Results

| Baseline year | Value |
|---|---|
| Cooling energy | 1864 MWh |
| of this chillers | 1130 MWh |
| of this hall fans | 438 MWh |
| of this water pumps | 227 MWh |
| of this tower fan | 69 MWh |
| IT energy (assumed load) | 8635 MWh |
| Yearly PUE | 1.296 |
| Free cooling | 354.5 h |
| Highest server inlet temperature | 25.0 °C |

![Cooling energy per month](../results/stage4/cooling_energy_per_month.png)

Two chillers run whenever free cooling is off, because the load is always above the rated capacity of one chiller.

### Other fixed supply temperatures

The choice of 10 °C matters for the comparison, so other fixed values were tried with hourly steps:

| Supply | Cooling energy | Yearly PUE | Free cooling |
|---|---|---|---|
| 8 °C | 1902 MWh | 1.300 | 80 h |
| 10 °C | 1864 MWh | 1.296 | 354 h |
| 12 °C | 1777 MWh | 1.286 | 737 h |
| 14 °C | 1794 MWh | 1.288 | 957 h |

Part of a later saving could also be reached by only changing the fixed setpoint to 12 °C. The optimizer is compared with both.

### Legal PUE limit

The German Energy Efficiency Act (EnEfG, § 11) limits the PUE of data centers that started operation before 1 July 2026. Status checked on 23 December 2026:

| | from 1 July 2027 | from 1 July 2030 (yearly average) |
|---|---|---|
| Act of 13 November 2023 | 1.5 | 1.3 |
| Amendment passed in December 2026 | 1.6 | 1.4 |

The Bundestag passed the amendment on 10 December 2026 and the Bundesrat did not object on 18 December 2026. It takes effect on the day after it is published in the Federal Law Gazette. It is not among the entries of the gazette up to number 431 of 28 December 2026.

The PUE of the baseline is below these limits, but it depends on the assumed plant and on the assumed 8 % for other loads. It says nothing about a real site.

### How to run it

1. `python stage4_report.py`
2. `pytest tests/test_baseline.py`

## Stage 5: plant control in TwinCAT

The PLC program controls the whole plant. Python takes the place of the equipment: `plant/live.py` calculates how temperatures and flows change from second to second, sends the sensor values to the PLC and gets the commands back. This is called software in the loop.

### Function blocks

| Block | Job |
|---|---|
| `FB_PlantControl` | connects all blocks, called once for each step |
| `FB_Setpoints` | watchdog, and limits for the setpoints from Python |
| `FB_Staging` | number of chillers and the free cooling valve |
| `FB_DutySelector` | chooses which of three equal units run (2 on duty, 1 standby) |
| `FB_Chiller` | start and stop sequence with interlocks and trips |
| `FB_Pump` | one pump or fan with run feedback and trips |
| `FB_PI` | speed of the pumps and the tower fan |
| `FB_Alarm` | active, acknowledged, cleared |

All limits and times are in `GVL_Limits`. They are assumptions, not data of a real chiller.

### Rules

- A chiller starts only after chilled water and condenser water flow are proven for 5 s. If one flow is lost for 5 s, it trips.
- A chiller runs at least 15 minutes and stays off at least 10 minutes. A trip or the operator stop works at once.
- A trip is latched. The operator must reset it, and the reset does not work while the fault is still there.
- When a chiller or pump trips, the standby unit is chosen in the next step.
- The chilled water setpoint from Python is limited to 8 to 16 °C, the tank flow to 60 m³/h and the number of chillers to 2.
- New setpoints are reached as a ramp (0.5 K per minute, tank flow 6 m³/h per minute). When the tank is charged, the chilled water pumps add its flow at once. Both were added in Stage 6, because sudden changes left the servers warm for some minutes.
- While the setpoint goes down, it waits when the water is more than 1 K warmer. Fewer chillers run only after the tank flow has reached its new value. Both were added in Stage 7.
- If the heartbeat of the optimizer stops for 60 s, the PLC uses 10 °C, stages the chillers by load and uses neither free cooling nor the tank.
- If the water or the server inlet gets too warm for 2 minutes, the PLC adds a chiller, no matter what the optimizer asks for.
- On a change to free cooling the chillers run until the tower water is cold enough. On the way back the valve closes only after the chillers have taken over.

### Example: chiller trip

![Chiller trip](../results/stage5/chiller_trip.png)

This run was controlled by the PLC program in TwinCAT, at 1000 kW assumed IT load and 15 °C wet-bulb temperature. The standby chiller was running 26 s after the trip. The chilled water reached at most 10.5 °C and the server inlet at most 25.1 °C, so the 27 °C limit was not reached. The water in the pipes and the heat stored in the hall cover the gap.

### TwinCAT and the Python copy

A full year would take too long on the PLC, and GitHub Actions cannot run TwinCAT. So `control/plc_rules.py` is a copy of the PLC rules in Python.

- From TwinCAT: the chiller trip example above and all tests marked `twincat`.
- From the Python copy: all tests without that mark and the full year runs.

`tests/test_plant_control.py` runs every interlock, trip, limit and takeover test on both. `tests/test_plc_against_copy.py` gives both the same inputs and compares every output in every step, in one planned scenario and in three with random setpoints and faults.

For these tests the PLC works in step mode: it does one step for each request from Python, and all its timers count process seconds. So the result does not depend on the speed of the computer. The Usermode Runtime is not real-time, and these tests do not say anything about real cycle times.

### Limits of the live plant

- There is only one cooling tower fan, without a standby. A fan trip only gives an alarm.
- Sensors are always right. A broken sensor is not detected.
- The delays and water volumes in `settings.py` are assumptions.

### How to run it

1. `powershell -ExecutionPolicy Bypass -File twincat\build_and_load.ps1 -Load`
2. `pytest -m "not twincat"` for the Python copy, `pytest -m twincat` for the PLC
3. `python stage5_report.py`, or with `--copy` if TwinCAT is not installed

## Stage 6: optimizer that plans 24 hours ahead

The optimizer uses model predictive control (MPC). Every 15 minutes it plans the next 24 hours, uses only the first 15 minutes of the plan, and then plans again with new measurements. So a wrong forecast is corrected in the next plan.

### How a plan is made

1. `optimizer/power_table.py` asks the plant model for the power of all useful settings and stores the answers in a table. Settings with too little cooling, a server inlet above 26 °C or a chiller above its rated capacity are not allowed.
2. `optimizer/planner.py` chooses the number of chillers, free cooling and the tank flow for each period, so that the 24 hours need the least energy. The first hour has steps of 15 minutes, the rest has hourly steps. The model is written in Pyomo and solved with HiGHS.
3. The best supply temperature for each choice comes from the table.
4. The setpoints of the first 15 minutes go to the PLC, which checks them again.

The plan keeps the tank between 6 and 94 % and ends with at least half of it cold. Otherwise every plan would empty the tank at its end. Starting a chiller or free cooling has a price in the plan, so that the plant does not switch all the time. This price is an assumption and is not counted as energy.

The plan stays 1 K below the 27 °C limit, because the real plant needs time to follow.

### Forecast

The year was calculated with two forecasts:

- Perfect: the measured weather of the next 24 hours. Nobody has this in reality, it shows the best case.
- With error: a random error is added, with a new forecast every 3 hours. **The size is an assumption**, no published value was found: standard deviation of the wet-bulb temperature 0.4 K now and 1.5 K after 24 hours, IT load 2 %.

### Results

Same plant, weather, IT load and 27 °C limit for all. These year runs use the plant model in steady state with steps of 15 minutes and the Python copy of the PLC limits, not TwinCAT.

| | Cooling energy | Yearly PUE | Highest server inlet |
|---|---|---|---|
| Baseline, fixed 10 °C | 1864 MWh | 1.296 | 25.0 °C |
| Baseline, fixed 12 °C | 1777 MWh | 1.286 | 25.0 °C |
| Simple rule with partial free cooling, fixed 12 °C | 1327 MWh | 1.234 | 25.0 °C |
| Optimizer without tank, perfect forecast | 1307 MWh | 1.231 | 25.9 °C |
| Optimizer, perfect forecast | 1270 MWh | 1.227 | 25.9 °C |
| **Optimizer, forecast with error** | **1271 MWh** | **1.227** | **25.9 °C** |

With the forecast error, the optimizer saves 592 MWh (31.8 %) against the baseline with 10 °C and 506 MWh (28.5 %) against the one with 12 °C.

![Where the saving comes from](../results/stage6/where_the_saving_comes_from.png)

**Most of this saving does not come from planning ahead.** The baseline uses free cooling only when it can do all the work. The optimizer also lets free cooling do a part of the work and one chiller the rest. A simple rule can do that too (`control/simple_rule.py`). Compared with this rule, the optimizer saves 55 MWh (4.2 %). About two thirds of that come from the tank. The simple rule changes without delays or start costs and was calculated in hourly steps.

![Cooling energy per month](../results/stage6/cooling_energy_per_month.png)

| Free cooling | Baseline 10 °C | Simple rule 12 °C | Optimizer, forecast with error |
|---|---|---|---|
| Hours without any chiller | 354.5 h | 2139 h | 3249 h |
| Hours with at least 10 % of the cooling | 354.5 h | 7676 h | 8226 h |
| Share of the yearly cooling | 4 % | 59 % | 61 % |

The tank: the optimizer discharged 41218 m³ in the year, which is 206 times its full volume. It charges when free cooling is strong and discharges in the warmer hours, mostly to avoid a chiller or to let it work less.

![Three days in April](../results/stage6/three_days_in_april.png)

The forecast error costs only about 0.1 % more energy than the perfect forecast. A new plan every 15 minutes corrects most of it, and the first step always uses measured values.

The optimizer starts chillers more often: 328 starts in the year, the baseline 48. All PUE values are below the legal limits listed in Stage 4, but they depend on the assumed plant.

### Check on the live plant

The year run has no delays. So four days were also calculated with the live plant and the full Python copy of the PLC program, in steps of 5 seconds:

| Day | Baseline 10 °C | Optimizer | Optimizer in the year model | Highest server inlet, optimizer |
|---|---|---|---|---|
| 15 January | 5091 kWh | 2113 kWh | 2111 kWh | 25.3 °C |
| 15 April | 5289 kWh | 3965 kWh | 3971 kWh | 25.1 °C |
| 15 July | 5582 kWh | 4641 kWh | 4588 kWh | 25.4 °C |
| 15 October | 5210 kWh | 3874 kWh | 3879 kWh | 25.1 °C |

Both models differ by at most 1.2 %. The table was calculated again after the corrections of Stage 7. The tank held less cold at the end of these days than at the start, so a single day looks a little too good for the optimizer. Over a year this does not matter.

The first version of this check failed: the server inlet reached 27.6 °C for some minutes when the setpoints jumped. After that the ramps were added to the PLC, and the plan got the margin of 1 K.

### Limits of these results

- The margin and the start prices were chosen with a few days of the same year 2025 that is reported here. Stage 13 tests them with a second year.
- The months were calculated separately, each with two extra days before it. In two trials with a longer start, two days differed by less than 1 %.
- The fans in real servers turn faster when the inlet air is warmer. The model does not include this. The mean inlet temperature is about 25.0 °C in both cases, but the optimizer goes up to 25.9 °C.
- Real chillers need a minimum condenser water temperature. The model does not check this for free cooling together with a chiller.
- Only energy is minimised, not the electricity price.

### How to run it

1. `python -m control.optimizer_run` calculates the year in three versions (long)
2. `python stage6_report.py`, and `python stage6_report.py --live` for the four days
3. `pytest tests/test_optimizer.py`

## Stage 7: live system and scenarios

Weather, optimizer, PLC and plant now run together. `live/system.py` does the same round again and again: read the weather, make a new plan every 15 minutes of process time, let the PLC do one step, move the plant forward.

### Time speed-up

The plant does not have to run in real time. With `--speed 30` half a minute of the plant takes one second. Without it, the system runs as fast as it can. The PLC does one step for each request and its timers count process seconds, so the speed does not change the result. If the computer is too slow for the chosen speed, no step is left out. With TwinCAT on the laptop used here, about 50 times real time was reached with steps of 1 s.

### Scenarios

The numbers here are from the first runs, without the mixing valve and extra server power. The files and plots in `results/stage7` were made again in Stage 14.

Each scenario starts 3 hours earlier, so that the plant is settled. The weather is the measured weather of 2025. All results in this table come from the PLC program in TwinCAT (Usermode Runtime, not real-time).

| Scenario | What happened | Stable again after | Highest server inlet | Limits broken |
|---|---|---|---|---|
| Chiller trip, 14 August, afternoon | The only running chiller fails. The next one runs after 26 s. The chilled water rises from 8 to 9 °C | 805 s | 25.1 °C | none |
| Pump trip, same time | A chilled water pump fails. The standby pump gets its start command 2 s later. No chiller stops | 2 s | 25.1 °C | none |
| Heatwave day, 14 August | 24 hours with up to 35 °C air temperature. The second chiller is started 4 times as planned, the PLC never has to help | no fault | 25.4 °C | none |
| Optimizer stops for one hour, 15 April | After 60 s without heartbeat the PLC uses its safe setpoints and starts a second chiller. When the optimizer is back, the PLC follows it again | 493 s, and 605 s after the return | 25.1 °C | none |
| Winter night, 13 January | 12 hours with free cooling only, no chiller runs | no fault | 25.2 °C | none |

14 August is the day of 2025 with the highest mean wet-bulb temperature. 2 July had warmer air, but the cooling tower feels the wet-bulb temperature.

Stable means for at least 5 minutes: chilled water within 0.5 K of its setpoint, server inlet not above 26 °C, and all needed chillers and pumps running. The checked limits are: server inlet 27 °C and the warning at 26.5 °C, tank between 5 and 95 %, and no chiller on without water flow.

The servers hardly notice the chiller trip, but the water needs 13 minutes to get back to 8 °C. At this setpoint the pumps run slowly, so it takes long until all the water in the pipes has been replaced.

![Chiller trip](../results/stage7/chiller_trip.png)

![Heatwave day](../results/stage7/heatwave.png)

![Optimizer stops](../results/stage7/optimizer_stops.png)

The plots of the other two scenarios, all messages and all values are in `results/stage7`.

The same five scenarios were also run with the Python copy of the PLC. All messages, key numbers and stored values were identical.

### What the first runs showed

The first runs found three mistakes, which were corrected:

- When the plan changed from two chillers with charging to one chiller with discharging, the chiller stopped at once, but the tank flow needed 10 minutes to turn around. The water got too warm. Now the PLC keeps the chiller until the tank flow is reached.
- The setpoint went down faster than one chiller could cool the water. The PLC took this for weak cooling and started another chiller. Now the setpoint waits for the water.
- In the model the air in the hall followed the water flow at once. A pump trip gave 27.6 °C at the servers for one second, and the pump speed changed up and down every second. Real coils store heat, so a delay of 20 s was added. **This value is an assumption.** With 5 to 40 s the highest inlet in the pump trip is between 25.5 and 25.1 °C.

The year results of Stage 6 do not change, because they use the steady state model and never change the tank flow that fast.

### Limits

- The optimizer runs in the same Python program as the plant. Its stop is simulated: no more heartbeat and no new plans.
- Only one fault at a time was tested.
- The faults come from the plant model. Real faults can look different, for example a sensor that shows a wrong value.

### How to run it

1. `powershell -ExecutionPolicy Bypass -File twincat\build_and_load.ps1 -Load`
2. `python -m live.scenarios chiller_trip --speed 30`. Other names: `pump_trip`, `heatwave`, `optimizer_stops`, `winter_night`, `all`. Add `--copy` if TwinCAT is not installed.
3. `python stage7_report.py` after `all` makes the table and the plots
4. `pytest tests/test_live_system.py`

## Stage 8: dashboard

The dashboard shows the live system of Stage 7 as a plant screen and lets an operator work with it. Both pictures were taken with the PLC program in TwinCAT (Usermode Runtime, not real-time).

![Normal operation in April with free cooling and one chiller](../results/stage8/normal_operation.jpg)

![Chiller trip on a hot afternoon, the next chiller has just started](../results/stage8/chiller_trip.jpg)

### What the screen shows

- Plant: tower, pumps, free cooling heat exchanger, chillers, tank and server hall with their state and live values. The pipe colour is the water temperature, blue at 8 °C and orange at 24 °C. Grey pipes have no flow.
- Top bar: PUE, total energy, total power, cooling power, server fans, outdoor and wet-bulb temperature, operating mode, and whether the PLC follows the optimizer or works alone.
- Plan: the 24-hour plan of the optimizer against the wet-bulb forecast. The yellow line is the current time.
- Alarms: they stay in the list until they are acknowledged and the cause is gone.
- Operator buttons: acknowledge, repair the faulty units, reset the trips. As in a real plant, a reset does not work while the fault is still there.
- Without new values, for example during a restart, the drawing is dimmed and stands still, so old values do not look like live ones.

### Before and after

The upper part compares the electric power now with the baseline (fixed 10 °C) in the same weather. The baseline is calculated with the steady state model, so this is a rough comparison. It also does not count the cold stored in the tank: while the optimizer charges the tank, it can need more power than the baseline, and later less. The fair comparison is the full year, shown below it. It includes the simple rule, because most of the saving comes from free cooling and only a smaller part from planning ahead.

### How it works

- `dashboard/runner.py` runs plant, optimizer and PLC in one thread. Only this thread touches the PLC.
- `dashboard/server.py` is a small FastAPI server. It sends the newest values to the browser four times per second over a WebSocket and puts the orders of the operator into a queue.
- `dashboard/static` is the page: plain HTML, SVG and JavaScript without a framework.

The server can only be reached from the same computer and refuses connections from other web pages. It has no login, so it must not be opened to a network like this.

### Checks

- A scenario started from the dashboard gives the same key numbers as the same scenario from the command line. This was tested with the Python copy of the PLC (pump trip).
- Chiller trip, acknowledge, repair and reset were tested with the copy and with TwinCAT.
- The chiller trip was run from the dashboard with TwinCAT. The result was the same as in Stage 7: stable again after 805 s, highest server inlet 25.1 °C, no limit broken.

### Limits

- With TwinCAT the speed 300x is not reached, see Stage 7. The screen shows the speed that is really reached. The heatwave day and the winter night are shown better with `--copy`.
- The program has one plant. All open browser windows show and control the same one.

### How to run it

1. `powershell -ExecutionPolicy Bypass -File twincat\build_and_load.ps1 -Load`
2. `python -m dashboard.server`, or `python -m dashboard.server --copy` if TwinCAT is not installed
3. Open `http://localhost:8060`
4. `pytest tests/test_dashboard.py`

## Stage 10: total energy with the servers' own fans

The PUE divides the energy of the whole site by the energy of the servers. The fans inside the servers belong to the servers. When warm air makes them turn faster, the energy of the servers grows, and the PUE can fall while the site needs more energy. So from this stage on two numbers are reported: the PUE and the total energy.

### Model

- `plant/servers.py`: extra server power = IT load x sensitivity x degrees above 24 °C. Nothing is added at 24 °C or below.
- Three cases: 0.35, 0.425 and 0.5 % per °C.
- The extra power becomes heat in the hall, so the plant has to cool it too. It also makes the server inlet a little warmer when the hall coils are at their limit. `plant/plant.py` repeats the calculation until power, heat and temperature fit together.
- The other loads (UPS, transformers, lighting) are 8 % of the IT power, including the extra power.
- Total energy = cooling + IT power with the extra power + other loads.
- The controls are the same as in stage 6 and do not know about the extra power. The default is no extra power, so the results of the earlier stages can still be made again.

### Sources, and where they differ

- Vlad C. Coroamă, [Temperature Optimisation in Data Centres](https://arxiv.org/abs/2509.26163), report for the Swiss Federal Office of Energy, 2025. The range of 0.35 to 0.5 % per °C is from this report. It was measured for whole server rooms, not for the fans alone. It was about the same everywhere between 23 and 29 °C, so the report does not show a starting point at 24 °C. The average was 0.57 % per °C in the first data center and 0.34 % in the second. For one of them the power of the whole building was measured too, and it showed no clear trend.
- [Data Center Operating Temperature: The Sweet Spot](https://i.dell.com/sites/content/business/solutions/whitepapers/en/Documents/data-center-operating-temperature-white-paper.pdf), white paper, 2011. Here the server fans reach their lowest speed at about 24 °C. This is the source of the threshold. In its test the lowest total energy was between 24 and 27 °C. The paper is from 2011, so newer servers can behave differently.
- [How to Balance Ambient Data Center Setpoints with IT Equipment Energy Use](https://www.energystar.gov/products/ask-the-experts/how-balance-ambient-data-center-setpoints-it-equipment-energy-use), ENERGY STAR, 2024. It says that a better PUE can come with a higher total energy. Its warning is about going above the recommended range, and this plant stays below 27 °C.

The model puts the threshold of one source and the slope of another together. Below 24 °C it can miss a small effect.

### Results

The plant had no mixing valve yet. All numbers are in `results/stage10/total_energy.csv`.

Middle case, 0.425 % more IT power per °C above 24 °C:

| | Cooling | Extra server power | Total energy | Total saved | PUE |
|---|---|---|---|---|---|
| Baseline, fixed 10 °C | 1867 MWh | 35.0 MWh | 11231 MWh | | 1.295 |
| Baseline, fixed 12 °C | 1781 MWh | 36.7 MWh | 11147 MWh | 85 MWh (0.8 %) | 1.285 |
| Simple rule, 12 °C | 1334 MWh | 36.7 MWh | 10700 MWh | 532 MWh (4.7 %) | 1.234 |
| Optimizer, forecast with error | 1277 MWh | 36.9 MWh | 10643 MWh | 588 MWh (5.2 %) | 1.227 |

What is left of the 592 MWh that the optimizer saves without this effect:

| Extra IT power per °C above 24 °C | Cooling saved | Total saved | Part of the 592 MWh |
|---|---|---|---|
| 0.35 % (low) | 591 MWh (31.6 %) | 589 MWh (5.2 %) | 99.4 % |
| 0.425 % (middle) | 590 MWh (31.6 %) | 588 MWh (5.2 %) | 99.3 % |
| 0.5 % (high) | 590 MWh (31.6 %) | 588 MWh (5.2 %) | 99.2 % |

![Total energy of the site](../results/stage10/total_energy.png)

| Middle case | Mean server inlet | Highest | Hours above 25.1 °C |
|---|---|---|---|
| Baseline, fixed 10 °C | 24.95 °C | 25.0 °C | 0 |
| Baseline, fixed 12 °C | 25.00 °C | 25.0 °C | 0 |
| Simple rule, 12 °C | 25.00 °C | 25.0 °C | 0 |
| Optimizer | 25.00 °C | 25.9 °C | 132.5 |

![Hours at each server inlet temperature](../results/stage10/server_inlet_hours.png)

- The extra server power is 0.26 to 0.41 % of the total energy, depending on control and case.
- Between 99.2 and 99.4 % of the optimizer's cooling saving stays as saving of total energy.
- The expected result was a larger loss, because an optimizer for cooling energy could gain by running the hall warmer. This is not what happens here. The hall fans hold 25 °C, and the inlet is warmer only when the water is too warm for that. The optimizer uses this in few hours.
- All controls run 1 °C above the point where the extra power starts. The fixed 25 °C is therefore the setting to look at next, not the water temperature alone.

### Checks

- `tests/test_server_fans.py`: no extra power at or below 24 °C, a straight line above, all electrical power that becomes heat in the hall is removed by the water, and the parts add up to the total energy.
- Without extra power, the baseline and the simple rule give the same yearly numbers as in stage 6.
- Every optimizer year has all 8760 hours, no missing cooling, and a server inlet below 27 °C.

### Limits

- The extra power is a published range used for an assumed hall. Nothing was measured here.
- The total power of the server fans is not known. The results show only the additional power above 24 °C.
- Faster server fans also move more air, which changes how much hot air flows back. The air flow in the model stays the same.
- Scenarios, dashboard and the table of changed assumptions are still without the extra power.

### How to run it

1. `python -m control.optimizer_run` calculates the optimizer years. This takes long, finished months are kept.
2. `python stage10_report.py`
3. `pytest tests/test_server_fans.py`

## Stage 11: optimizer for total energy

Until now the optimizer looked for the lowest cooling energy. With server fans in the model this is not the same as the lowest total energy. So it got a second goal, and the old one stays as an option.

### What changed

- `optimizer/planner.py`: `goal="cooling"` (as before) or `goal="total"`. The second one adds the extra server power, times 1.08 for the other loads that grow with it.
- `choose_inlet=True` lets the optimizer choose the server inlet setpoint: 24, 24.5, 25, 25.5 or 26 °C. Before, the hall was always held at 25 °C, so neither goal could have changed the temperature much. The default is still 25 °C.
- The highest setpoint is the limit that the plan already had, 1 K below the recommended 27 °C.
- `optimizer/power_table.py` now has the inlet setpoint as one more input. At 25 °C the new table is identical to the old one.
- A change of the inlet setpoint has the same small price in the plan as a change of the water temperature, so that it does not move without need. The size of this price is an assumption.
- For comparison the simple rule was also calculated with 24 and 26 °C.

Lowest cooling energy and lowest PUE are almost the same goal, but not exactly, because the extra server power is in the lower part of the PUE fraction. They differ only in hot weather, where all temperatures give nearly the same energy.

### Results

The plant had no mixing valve yet. The results with the valve are in the [README](../README.md#lowest-pue-or-lowest-total-energy). All numbers are in `results/stage11/yearly_results.csv`.

Middle case, 0.425 % per °C:

| | Total energy | PUE | Cooling | Extra server power | Free cooling, all or part | No chiller | Mean inlet |
|---|---|---|---|---|---|---|---|
| Simple rule, 24 °C | 10752 MWh | 1.245 | 1426 MWh | 0.0 MWh | 8384 h | 1910 h | 24.0 °C |
| Simple rule, 25 °C | 10700 MWh | 1.234 | 1334 MWh | 36.7 MWh | 8760 h | 2107 h | 25.0 °C |
| Simple rule, 26 °C | 10672 MWh | 1.225 | 1267 MWh | 73.4 MWh | 8760 h | 2262 h | 26.0 °C |
| Optimizer, fixed 25 °C | 10643 MWh | 1.227 | 1277 MWh | 36.9 MWh | 8680 h | 3251 h | 25.0 °C |
| Optimizer for lowest PUE | 10603 MWh | **1.218** | 1198 MWh | 73.3 MWh | 8748 h | 3837 h | 26.0 °C |
| Optimizer for lowest total energy | **10596 MWh** | 1.219 | 1206 MWh | 59.7 MWh | 8760 h | 3830 h | 25.6 °C |

![Lowest PUE against lowest total energy](../results/stage11/lowest_pue_or_lowest_total.png)

The two goals against each other in the three cases:

| Extra IT power per °C above 24 °C | Total energy, goal PUE | Total energy, goal total | Difference | PUE of the two |
|---|---|---|---|---|
| 0.35 % (low) | 10588 MWh | 10583 MWh | 4.4 MWh (0.04 %) | 1.2176 / 1.2184 |
| 0.425 % (middle) | 10603 MWh | 10596 MWh | 7.4 MWh (0.07 %) | 1.2176 / 1.2186 |
| 0.5 % (high) | 10619 MWh | 10608 MWh | 10.8 MWh (0.10 %) | 1.2176 / 1.2189 |

The best temperature depends on the weather (wet-bulb temperature):

- **Cold, about 1 °C and below: 24 °C.** Free cooling does all the work anyway. Warmer air saves little pump and fan power and costs more in the servers. Here the choice of the goal matters most.
- **Mild, about 4 to 17 °C: 26 °C.** Warmer air lets free cooling do more of the work. This saves more than the server fans cost, so both goals want the same.
- **Hot, about 20 °C and above: 24 °C.** Free cooling helps little. The differences are small.

- Planning for total energy needs 4.4, 7.4 and 10.8 MWh less than planning for the lowest PUE (low, middle, high case). This is 0.04 to 0.10 % of the total energy.
- The solver stops when a plan is within 0.2 % of the best one. For a year this is about 2.5 MWh, so the differences are larger than this, but in the low case not by much.
- Choosing the temperature brings more than choosing the goal. Against the optimizer with fixed 25 °C, the old goal saves 47, 39 and 32 MWh and the new goal 51, 47 and 43 MWh.
- Against the simple rule at 26 °C, the optimizer for total energy needs 72, 76 and 79 MWh less (0.7 %).

Mean server inlet by month with the goal total energy, middle case:

| Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 24.9 | 24.9 | 25.5 | 25.9 | 26.0 | 25.8 | 25.9 | 25.8 | 26.0 | 26.0 | 25.6 | 25.2 |

With the goal lowest PUE it is 26.0 °C in every month.

### Best temperature without tank and planning

To see the reason, the plant was also calculated for 1000 kW in steady state, with the best water temperature and mode for each inlet. Total power in kW, middle case:

| Wet-bulb temperature | 23 °C | 24 °C | 25 °C | 26 °C | 27 °C |
|---|---|---|---|---|---|
| -5 °C | 1162.7 | **1161.4** | 1164.9 | 1168.7 | 1172.7 |
| 6 °C | 1230.5 | 1222.9 | 1222.4 | 1197.3 | **1188.9** |
| 12 °C | 1270.5 | 1260.0 | 1255.5 | 1250.5 | **1248.0** |
| 21 °C | **1319.3** | 1321.0 | 1326.8 | 1329.8 | 1330.7 |

At 6 °C the jump between 25 and 26 °C is the chiller: with 26 °C it can stay off. All values are in `results/stage11/best_inlet_steady_state.csv`. The optimizer may not use the 23 and 27 °C columns.

### Checks

- `tests/test_total_energy_goal.py`: the inlet stays at 25 °C when the plan may not choose it, each goal is at least as good as the other one at its own number (with a small tolerance), and the estimate in the planner fits the plant model.
- The comparison of the goals over two days is done without the tank. With the tank the two plans end with different amounts of cold water, and then the energy of two days cannot be compared.
- Every year has all 8760 hours, less than 0.5 kW missing cooling and a server inlet of at most 26 °C.

### Limits

- The PLC holds 25 °C and has no setpoint for the server inlet. The changing temperature was given directly to the plant model.
- The best temperature is at 24 °C in cold weather because the model has no extra server power below 24 °C. This threshold is from one source from 2011, see stage 10.
- In mild weather the best value is at the upper limit of 26 °C.
- One weather year and one assumed plant.

### How to run it

1. `python -m control.optimizer_run` calculates the optimizer years. This takes long, finished months are kept.
2. `python stage11_report.py`
3. `pytest tests/test_total_energy_goal.py`

## Stage 12: minimum condenser water temperature and inlet setpoint

### Why a minimum

In a chiller the pressure in the condenser pushes the refrigerant back to the evaporator. The pressure depends on the temperature of the condenser water. With too cold water there is not enough pressure, and the chiller can stop or be damaged. When the chillers run alone, the tower holds 20 °C and there is no problem. With free cooling the tower fan runs at full speed to make cold water, and a chiller that helps at the same time gets this water too.

### The value of 18.3 °C

- The EnergyPlus data set of the chiller has no minimum for operation. The 12.78 °C in it is only the lower end of the curves.
- The installation and operation manual of the same chiller type, [Centrifugal Water Chillers, IOM 1274-3](https://www.manualslib.com/manual/3171444/Daikin-Wsc.html?page=53), describes a tower bypass valve that keeps a minimum condenser water temperature. The default target is 65 °F (18.3 °C).
- [Optimizing Centrifugal Chiller Systems](https://www.achrnews.com/articles/158905-optimizing-centrifugal-chiller-systems) says that a chiller which needs 65 °F or warmer should have a bypass valve.

So 18.3 °C is a default setting, used here as the minimum. No source gave a time for how long the water may be colder. The times below are assumptions.

### Plant model

- The order of the water is now: tower, free cooling heat exchanger, mixing valve, condenser pumps, chillers, tower.
- The valve sends a part of the warm water from the condensers directly back to the pumps. Only the rest flows over the tower and the heat exchanger. This is why the valve costs free cooling.
- The valve has no pump of its own. This is an assumption. With an extra pump the tower would keep its full flow and the cost would be lower, but the pump needs power too.
- The live model has a separate water volume of 2 m³ around the condensers, and the valve needs 60 s from closed to open. Both are assumptions.
- `CONDENSER_SETPOINT_C = None` in `settings.py` gives the plant without the valve. With it, a part of the stored stage 11 year was calculated again with the same result.

### PLC

- A PI controller (gain 10 % per K, integral time 30 s) holds 18.8 °C. This is 0.5 K above the minimum, so that small swings do not go below it. The valve works only while a chiller and a condenser pump run.
- Below 18.3 °C for 300 s with a chiller on: alarm 16, and free cooling is stopped until the operator resets. The tower fan goes to its lowest speed until the water is warm enough.
- Below 18.3 °C for 900 s: trip of the chiller, cause 6.
- When all chillers have tripped, free cooling is always allowed, also without the optimizer.
- The server inlet setpoint now comes from the optimizer. The PLC allows 24 to 26 °C, changes it by at most 0.2 K per minute, and goes back to 25 °C when the optimizer is lost. A value that is not a number is refused.

![Mixing valve on the PLC](../results/stage12/mixing_valve.png)

Both runs are on TwinCAT, at 7 °C wet-bulb temperature. The water falls quickly when free cooling stops, because the heat exchanger no longer warms it.

### What went wrong

- The first PI values (5 % per K, 120 s) were too slow. The chiller tripped before the valve had opened far enough.
- In the first version there was only the alarm and the trip. With a stuck valve all three chillers tripped one after the other, because each new one got the same cold water. At 10 °C wet-bulb temperature the servers then got 28.7 °C. So the PLC now stops free cooling first.
- Stopping free cooling alone was also wrong. In hard frost all chillers still tripped, free cooling was locked, and the hall had no cooling at all. So free cooling comes back when no chiller is left.
- With 600 s until the trip the water was often not warm in time. With 900 s no chiller trips above about 3 °C wet-bulb temperature. Below that, one or two trip and the standby takes over. The highest server inlet in these tests was 25.7 °C.

### Results of the year

The table is in the [README](../README.md#what-does-the-condenser-water-minimum-cost), all numbers are in `results/stage12/yearly_results.csv`.

- The simple rule pays most, 22.8 MWh. The optimizer pays 1.9 to 6.6 MWh of cooling energy.
- With a fixed inlet of 25 °C the optimizer runs 95 hours more without a chiller than before.
- The solver stops within 0.2 % of the best plan, about 2.5 MWh for a year. The cost with a free inlet temperature (1.9 and 2.6 MWh) is not larger than this.
- The simple estimate in the table of changed assumptions gave 8 MWh for the simple rule. It did not include the lost free cooling.
- Planning for total energy still needs less total energy than planning for the lowest PUE: 7.9 MWh, before 7.4 MWh.
- Only the middle case of the server fans was calculated again.

### Checks

- `tests/test_plant.py`, `tests/test_live_plant.py`: mixing by hand, energy balance with the valve, no change when the water is warm, and the live plant settles at the values of the year model.
- `tests/test_plant_control.py`: on TwinCAT and on the copy. The valve opens and holds the temperature, alarm after 300 s, trip after 900 s, stuck valve at -12 to 10 °C, all chillers lost, limits and ramp of the inlet setpoint.
- `tests/test_plc_against_copy.py`: the random events now include a stuck valve, a wrong sensor and changing inlet setpoints. TwinCAT and the copy give the same outputs.
- `tests/test_live_system.py`: the optimizer sets the server inlet to 24 °C on a cold night, on TwinCAT and on the copy.
- The five scenarios of stage 7 were run again on TwinCAT. Times changed by 2 s, temperatures by at most 0.02 °C.

### Limits

- A wrong condenser water sensor is not noticed. In a test with a sensor that always showed 18.2 °C, all chillers tripped and the hall reached 38.5 °C before free cooling could take over.
- The year model is in steady state. The minutes after a chiller start with cold water are not in the year numbers.
- The four live days of stage 6, the pictures of the dashboard and the table of changed assumptions are still without the valve.

### How to run it

1. `python -m control.optimizer_run forecast_error server_fans_middle lowest_cooling_middle lowest_total_middle` calculates the optimizer years with the valve. The years without it must exist in `data/optimizer_runs`. To make them, set `CONDENSER_SETPOINT_C = None` in `settings.py` and run the same command.
2. `python stage12_report.py` for the year
3. `python stage12_report.py --plc` for the valve on TwinCAT

## Stage 13: a second weather year

### Why

The margin of 1 K and the start costs of the optimizer were chosen with a few days of 2025, and 2025 is also the year that was reported. This is like checking an answer with the same example it was made from. The year 2024 was not used for any choice, so it is an independent test. `settings.py` is unchanged.

### Weather of 2024

- Same station and same preparation as 2025: Frankfurt/Main, 8784 hours (leap year). 8778 hours are measured and 6 hours are filled with a straight line.
- The wet-bulb temperature was checked against the values of DWD (8552 hours): mean difference -0.02 K. The largest is 0.88 K. Only 4 hours differ by more than 0.3 K.
- The errors of the weather forecast are made with the same random numbers as for 2025.

Mean wet-bulb temperature in °C:

| | Jan | Feb | Mar | Apr | May | Jun | Jul | Aug | Sep | Oct | Nov | Dec | Year |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2024 | 1.0 | 6.5 | 6.7 | 8.1 | 13.0 | 14.4 | 16.3 | 17.2 | 14.0 | 10.8 | 5.1 | 2.4 | 9.65 |
| 2025 | 1.9 | 1.6 | 4.7 | 8.4 | 10.4 | 15.6 | 15.5 | 15.3 | 13.1 | 9.6 | 4.8 | 3.1 | 8.71 |

### Results

The main table is in the [README](../README.md#the-same-settings-in-a-second-weather-year), all numbers are in `results/stage13/yearly_results.csv`. All of them are with the mixing valve of Stage 12.

Without extra server power (as in Stage 6):

| | Cooling 2024 | Cooling 2025 | Saved 2024 | Saved 2025 |
|---|---|---|---|---|
| Baseline, fixed 10 °C | 1886.1 MWh | 1863.9 MWh | | |
| Simple rule, 12 °C | 1420.6 MWh | 1349.2 MWh | 24.7 % | 27.6 % |
| Optimizer, forecast with error | 1342.8 MWh | 1278.0 MWh | 28.8 % | 31.4 % |
| Optimizer, perfect forecast | 1340.9 MWh | 1276.3 MWh | 28.9 % | 31.5 % |
| Optimizer, perfect forecast, no tank | 1386.9 MWh | 1318.6 MWh | 26.5 % | 29.3 % |

Goal lowest PUE against goal lowest total energy:

| Extra IT power per °C above 24 °C | Difference 2024 | Difference 2025 |
|---|---|---|
| 0.35 % (low) | 4.3 MWh (0.04 %) | 4.6 MWh (0.04 %) |
| 0.425 % (middle) | 7.0 MWh (0.07 %) | 7.9 MWh (0.07 %) |
| 0.5 % (high) | 9.5 MWh (0.09 %) | 11.1 MWh (0.10 %) |

Cost of the condenser water minimum in cooling energy, middle case:

| | 2024 | 2025 |
|---|---|---|
| Simple rule, 12 °C | 24.5 MWh | 22.8 MWh |
| Optimizer, fixed 25 °C | 7.5 MWh | 6.6 MWh |
| Optimizer for lowest PUE | 2.5 MWh | 2.6 MWh |
| Optimizer for lowest total energy | 2.2 MWh | 1.9 MWh |

One order changes: the simple rule with 26 °C needs 1 MWh less cooling energy than the optimizer at 25 °C in 2025, and 4 MWh more in 2024. In total energy the optimizer is better in both years.

### Why the savings are smaller

2024 had 3059 hours with a wet-bulb temperature of 7 °C or less, 2025 had 3295. 2024 had 809 hours with 18 °C or more, 2025 had 409. Free cooling saves most in the cold hours and almost nothing in the hot ones.

As a check, the mean power of 2025 at each full degree was multiplied with the hours of 2024:

| | 2025 | 2024 from this estimate | 2024 calculated |
|---|---|---|---|
| Baseline, fixed 10 °C | 1867.4 MWh | 1893.8 MWh | 1889.7 MWh |
| Simple rule, 12 °C | 1356.7 MWh | 1430.6 MWh | 1428.2 MWh |
| Optimizer, fixed 25 °C | 1283.5 MWh | 1345.7 MWh | 1348.6 MWh |
| Optimizer for lowest total energy | 1207.5 MWh | 1266.0 MWh | 1265.6 MWh |

So nearly the whole difference comes from the weather, and not from settings that fit only 2025.

### Live plant and failures with weather of 2024

Four days with the live plant and the Python copy of the PLC, in steps of 5 seconds:

| Day of 2024 | Baseline 10 °C | Optimizer | Optimizer in the year model | Highest server inlet, optimizer |
|---|---|---|---|---|
| 15 January | 3852 kWh | 1991 kWh | 1991 kWh | 25.1 °C |
| 15 April | 5143 kWh | 3294 kWh | 3280 kWh | 25.5 °C |
| 15 July | 5603 kWh | 5003 kWh | 5007 kWh | 25.4 °C |
| 15 October | 5167 kWh | 3803 kWh | 3808 kWh | 25.1 °C |

Both models differ by at most 0.5 %. As in Stage 6, the tank can hold less cold at the end of a day than at the start, so a single day can look too good.

The five failure scenarios on TwinCAT. The hot day is 13 August 2024, the day with the highest mean wet-bulb temperature. No limit was broken.

| Scenario | What happened | Highest server inlet |
|---|---|---|
| Chiller trip | next chiller runs after 26 s, water stable again after 897 s (899 s with the extra server power of Stage 14) | 25.1 °C |
| Pump trip | standby pump gets its start command after 2 s | 25.1 °C |
| Heatwave day | second chiller started 3 times as planned | 25.4 °C |
| Optimizer stops for one hour | PLC goes on alone with safe setpoints | 25.1 °C |
| Winter night | free cooling only, no chiller | 25.2 °C |

### What went wrong

The first run of the scenarios gave impossible temperatures. The report used one PLC connection for all five, so the PLC still knew the trips and running units of the scenario before, while the simulated plant started new. Now each scenario starts the PLC program fresh, as in Stage 7.

### Limits

- Both years are from the same station. The test says nothing about another climate.
- In a few hours up to 0.5 kW of about 1000 kW cooling were missing, in both years. In the optimizer runs this was 0.4 kW at most, on 11 November 2024 at 14:30 UTC: free cooling ran alone with the fan at full speed.
- The solver stops within 0.2 % of the best plan, about 2.5 MWh for a year. The cost of the minimum with a free inlet temperature is not larger than this.

### How to run it

1. `python -m inputs.prepare_weather 2024` makes the weather year again. The result is in the repository.
2. `python -m control.optimizer_run 2024 2025` calculates the optimizer years with the valve. This takes very long, finished months are kept.
3. `python stage13_report.py`
4. `python stage13_report.py --minimum`. This needs the years without the valve: set `CONDENSER_SETPOINT_C = None` in `settings.py` and run `python -m control.optimizer_run 2024 forecast_error server_fans_middle lowest_cooling_middle lowest_total_middle`, and set the value back.
5. `python stage13_report.py --days` and `python stage13_report.py --plc` (needs TwinCAT)

## Stage 14: the README and dashboard for the new question

### What changed

- The README now starts with the question "lowest PUE or lowest total energy?". The earlier results are part of the method.
- All main tables of the README are now for the same plant, with the mixing valve and with extra server power. Tables of earlier states moved to the notes of Stages 10 and 11.
- `stage14_report.py` makes the plots of the README from the stored years of Stage 13. No year was calculated again.
- The live system now includes the extra power of the servers (0.425 % per °C above 24 °C). So the scenarios and the dashboard have it too.
- The dashboard shows total energy, total power and the server fans next to the PUE. The baseline beside it is calculated with the same extra power. The year table shows cooling, server fans, total energy and PUE.

### Checks

- The five scenarios were calculated again on TwinCAT with the weather of both years. The numbers changed only a little, and no limit was broken.
- A new test compares the total power, the server fans and the PUE of the dashboard with a calculation by hand.
- The optimizer in the dashboard still plans with a fixed 25 °C, so the server fans are always near 4 kW there.
- The amendment of the Energy Efficiency Act was not in the Federal Law Gazette up to number 431 of 28 December 2026.

### How to run it

1. `python stage14_report.py`
2. `python -m live.scenarios all`, then `python stage7_report.py`, and `python stage13_report.py --plc`, all with TwinCAT
3. `python -m dashboard.server`
