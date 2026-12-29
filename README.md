# Lowest PUE or lowest total energy? A data center cooling optimizer

[![tests](https://github.com/abdulrehman0306/Data_Center_Cooling_Optimizer/actions/workflows/tests.yml/badge.svg)](https://github.com/abdulrehman0306/Data_Center_Cooling_Optimizer/actions/workflows/tests.yml)

Does a data center with the lowest PUE also need the least energy? This project tests it on a simulated chilled water plant for a 1 MW hall, with a TwinCAT 3 PLC program that runs the plant safely and a Python optimizer that plans the cooling 24 hours ahead for one goal or the other.

![A chiller trips on a hot afternoon and the next one takes over](results/stage8/chiller_trip_demo.gif)

A chiller trips on a hot afternoon and the PLC starts the next one. Recorded with the PLC program in TwinCAT, about 10 times faster than real time.

## Results at a glance

| | |
|---|---|
| Total energy of the site in one year | **10598 MWh** instead of 11231 MWh with fixed setpoints (5.6 % less, and 5.3 % less with the weather of a second year) |
| Lowest PUE against lowest total energy | they are not the same, but close: planning for the lowest PUE needs **0.04 to 0.10 %** more total energy |
| Part of the cooling saving that is real | **96 %**: 660 MWh less for cooling, but servers in warmer air need more, so 633 MWh are left |
| Best server inlet temperature | **26 °C** in mild weather, **24 °C** in frost and on very hot days (allowed range 24 to 26 °C) |
| Chiller trip on a hot afternoon | next chiller runs after **26 s**, server inlet at most **25.1 °C** (limit 27 °C) |

All of this is simulated. The weather is measured, the IT load and the plant sizes are assumptions, and the extra power of the servers is taken from published measurements at other sites. The years were calculated with a Python copy of the PLC limits, the chiller trip with TwinCAT.

## The problem

After the servers, cooling is the largest energy user in a data center. Its efficiency is usually given as PUE (power usage effectiveness): the energy of the whole site divided by the energy of the servers. A lower value is better, and 1.0 would mean that everything goes to the servers.

In Germany the PUE is also a legal limit. The Energy Efficiency Act (EnEfG, § 11) limits it for data centers that started operation before 1 July 2026:

| | from 1 July 2027 | from 1 July 2030 (yearly average) |
|---|---|---|
| Act of 13 November 2023 | 1.5 | 1.3 |
| Amendment passed in December 2026 | 1.6 | 1.4 |

Status checked on 29 December 2026: the Bundestag passed the amendment on 10 December and the Bundesrat did not object on 18 December, but it was not yet published in the Federal Law Gazette (checked up to number 431 of 2026). Until then the values of the act apply. Sources are listed below.

**Why the PUE can reward the wrong thing.** Warmer air in the hall saves cooling energy. But servers turn their own fans faster in warm air, and this power counts as energy of the servers. It makes the lower number of the fraction larger. An example: a hall with 1000 kW of servers, 200 kW for cooling and 80 kW for other loads has a PUE of 1.280. If the servers now need 8.5 kW more and the cooling stays the same, the PUE falls to 1.278, although the site needs about 9 kW more. [ENERGY STAR](https://www.energystar.gov/products/ask-the-experts/how-balance-ambient-data-center-setpoints-it-equipment-energy-use) warns about this effect too.

So the question is: **how different are the two goals over a whole year of measured weather, and what does it cost to follow only the PUE?**

The simulated plant is below all four legal values, even with fixed setpoints. This depends on the assumed plant and says nothing about a real site. With other assumptions the fixed setpoints can be above 1.3, see [below](#how-much-do-the-assumptions-matter).

## How the system is split

```mermaid
flowchart LR
    F[Weather forecast] --> O[Optimizer<br>Python, MPC]
    O -- setpoints and heartbeat --> P[PLC program<br>TwinCAT 3]
    P -- commands --> S[Plant simulator<br>Python]
    S -- sensor values --> P
    S -- measured values --> O
    S --> D[Dashboard<br>FastAPI]
    P --> D
    D -- operator buttons --> P
```

- **PLC (Structured Text, `twincat/`)**: start and stop sequences, standby units, interlocks, alarms, trips and limits. It also controls the mixing valve that keeps the condenser water of the chillers warm enough. It is always in charge of safety. It limits every setpoint from Python, and if the heartbeat of the optimizer stops, it goes on alone with safe setpoints.
- **Plant simulator (`plant/`)**: takes the place of the real equipment. It gets the commands of the PLC and gives back temperatures, flows and feedback signals.
- **Optimizer (`optimizer/`)**: plans the next 24 hours every 15 minutes: chilled water temperature, server inlet temperature, chillers, free cooling and tank. It only suggests setpoints.
- **Dashboard (`dashboard/`)**: plant screen, plan, alarms, operator buttons and test scenarios. It shows the total energy and the server fans next to the PUE.

A year is too long for the PLC, and GitHub has no TwinCAT. So `control/plc_rules.py` is a copy of the PLC rules in Python. Tests give both the same inputs and compare every output in every step.

| Result | Calculated with |
|---|---|
| Scenarios, chiller trip, pictures of the dashboard | PLC program in TwinCAT |
| Year results | Python, with the PLC limits copied to Python |
| Tests on GitHub and in Docker | Python copy of the PLC |

TwinCAT runs here as Usermode Runtime. It runs the same PLC code, but it is not real-time.

## Data and assumptions

Measured or published:

- Weather: Deutscher Wetterdienst (DWD), [Climate Data Center](https://opendata.dwd.de/climate_environment/CDC/), licence [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Station Frankfurt/Main, years 2024 and 2025. Changes: gaps filled and wet-bulb temperature added, see [notes of stage 2](docs/stages.md#stage-2-weather-and-it-load).
- Wet-bulb formulas: World Meteorological Organization, Guide to Instruments and Methods of Observation (WMO-No. 8).
- Chiller curves: EnergyPlus data set [Chillers.idf](https://github.com/NREL/EnergyPlus/blob/develop/datasets/Chillers.idf), entry "WSC 816kW/6.74COP/Vanes" (CoolTools project, curves from data collected 1991 to 2001). Formulas: EnergyPlus Engineering Reference, [Chillers](https://bigladdersoftware.com/epx/docs/24-1/engineering-reference/chillers.html).
- Cooling tower: Merkel's theory as described in the EnergyPlus Engineering Reference, [Cooling Towers](https://bigladdersoftware.com/epx/docs/24-1/engineering-reference/cooling-towers-and-evaporative-fluid-coolers.html). Influence of water and air flow: Braun, Klein, Mitchell, [Effectiveness Models for Cooling Towers and Cooling Coils](https://www.osti.gov/biblio/5770692), ASHRAE Transactions, 1989, with the typical exponent -0.6.
- Minimum condenser water temperature of 18.3 °C (65 °F): this is the default target of the tower bypass valve in the manual of the same chiller type, [Centrifugal Water Chillers, IOM 1274-3](https://www.manualslib.com/manual/3171444/Daikin-Wsc.html?page=53). The chiller data set gives no minimum for operation. That a chiller with such a limit needs a bypass valve is also in [Optimizing Centrifugal Chiller Systems](https://www.achrnews.com/articles/158905-optimizing-centrifugal-chiller-systems), 2017.
- Server inlet limit: ASHRAE TC 9.9, Thermal Guidelines for Data Processing Environments, fifth edition, 2021 (recommended 18 to 27 °C for classes A1 to A4).
- Extra server power in warm air: 0.35 to 0.5 % of the IT power per °C, from Vlad C. Coroamă, [Temperature Optimisation in Data Centres](https://arxiv.org/abs/2509.26163), report for the Swiss Federal Office of Energy, 2025. The starting point of 24 °C is from [Data Center Operating Temperature: The Sweet Spot](https://i.dell.com/sites/content/business/solutions/whitepapers/en/Documents/data-center-operating-temperature-white-paper.pdf), white paper, 2011. The middle value is 0.425 %. This is a published range used for an assumed hall, not a measurement of this hall. The two sources do not fit together in every point, see [notes of stage 10](docs/stages.md#stage-10-total-energy-with-the-servers-own-fans).
- Why a low PUE can mislead: [How to Balance Ambient Data Center Setpoints with IT Equipment Energy Use](https://www.energystar.gov/products/ask-the-experts/how-balance-ambient-data-center-setpoints-it-equipment-energy-use), ENERGY STAR, 2024.
- PUE: [ISO/IEC 30134-2](https://www.iso.org/standard/30134-2).
- PUE limits: [EnEfG § 11](https://www.gesetze-im-internet.de/enefg/__11.html), and for the amendment Bundesrat documents [733/26](https://dserver.bundestag.de/brd/2026/0733-26.pdf) and [733/26 (Beschluss)](https://dserver.bundestag.de/brd/2026/0733-26B.pdf).

Assumed, because no public data was found:

- IT load: 1000 kW nominal, 5 % higher in the afternoon, 5 % lower at night and at the weekend.
- Plant: three chillers of 816 kW with one as standby, three pumps in each water circuit, one cooling tower, a free cooling heat exchanger and a 200 m³ tank. All sizes are in `settings.py`.
- Other loads for the PUE: 8 % of the IT load for UPS, transformers and lighting.
- Error of the weather forecast: 0.4 K now, growing to 1.5 K after 24 hours (standard deviation of the wet-bulb temperature).
- All limits and times in the PLC, for example 15 minutes minimum run time of a chiller.

## Method

**Plant model.** Each unit has a small model: published curves for the chillers, affinity laws for the pumps, an effectiveness model for the tower and heat exchangers. The model was compared with hand calculations, and over the year the heat that goes into the tower water also leaves it.

**Server fans.** Above 24 °C inlet the servers need 0.35, 0.425 or 0.5 % more power per °C. The extra power is also heat that the plant has to remove. Every year was calculated with all three values. Tables without a note use the middle one.

**Free cooling.** The cooling tower cools the water alone and the chillers stay off, or it does a part of the work and a chiller the rest. The warmer the chilled water and the hall may be, the more hours of the year this works.

**Four strategies** are compared, with the same plant, weather, IT load and limits:

1. Baseline: fixed 10 °C chilled water and 25 °C server inlet, free cooling only when it can do all the work, which is below about -2 °C outdoor temperature.
2. Simple rule: fixed 12 °C and 25 °C, but free cooling may also do a part of the work.
3. Optimizer for lowest PUE: it plans for the lowest cooling energy, which in practice gives the lowest PUE.
4. Optimizer for lowest total energy: the same optimizer, but it also counts the extra power of the servers.

Both optimizers may choose a server inlet from 24 to 26 °C. The upper value is 1 °C below the recommended limit. Some tables also show the optimizer with a fixed 25 °C, to see what the free temperature brings.

**Optimizer.** This is model predictive control (MPC): plan 24 hours, use only the first 15 minutes, then plan again with new measurements. It chooses the water temperature, the server inlet, the number of chillers, free cooling and the use of the tank. The model is written in Pyomo and solved with HiGHS.

**PLC program.** One function block for each kind of equipment. A chiller starts only when both water flows are proven. A trip stays until the operator resets it, and the reset does not work while the fault is still there. A mixing valve keeps the condenser water of the chillers at 18.3 °C or above. If it is stuck, the PLC stops free cooling before a chiller trips.

**How the project got here.** The first version had only one goal, the lowest cooling energy at a fixed 25 °C. It showed that most of the saving comes from using free cooling together with a chiller, and that a simple rule can do this too. The extra server power, the choice of the inlet temperature, the mixing valve and a second weather year were added after that. The details, checks and mistakes found on the way are in the [notes of each stage](docs/stages.md).

## Results

### The four strategies

One year with the weather of 2025:

| | Total energy | Saved | PUE | Cooling | Extra server power | Mean inlet | No chiller |
|---|---|---|---|---|---|---|---|
| Baseline | 11231 MWh |  | 1.295 | 1867 MWh | 35.0 MWh | 24.9 °C | 354.5 h |
| Simple rule | 10722 MWh | 509 MWh (4.5 %) | 1.236 | 1357 MWh | 36.7 MWh | 25.0 °C | 2107 h |
| Optimizer for lowest PUE | 10606 MWh | 625 MWh (5.6 %) | **1.218** | 1201 MWh | 73.3 MWh | 26.0 °C | 3858 h |
| **Optimizer for lowest total energy** | **10598 MWh** | 633 MWh (5.6 %) | 1.219 | 1207 MWh | 59.9 MWh | 25.6 °C | 3862 h |

Total energy is servers, cooling and other loads together. The servers use most of it, so 5.6 % less for the site means 35 % less for cooling.

Most of the saving comes from better use of free cooling. The simple rule already saves 509 MWh, and the optimizer for lowest total energy saves 124 MWh more. For a real site this would be the first thing to know: a better fixed rule brings most of the saving, the optimizer brings the rest.

### Lowest PUE or lowest total energy?

| Extra server power per °C above 24 °C | Goal lowest PUE | Goal lowest total energy | Difference | PUE of the two |
|---|---|---|---|---|
| 0.35 % (low) | 10590 MWh | 10586 MWh | 4.6 MWh (0.04 %) | 1.2179 / 1.2186 |
| 0.425 % (middle) | 10606 MWh | 10598 MWh | 7.9 MWh (0.07 %) | 1.2179 / 1.2189 |
| 0.5 % (high) | 10622 MWh | 10611 MWh | 11.1 MWh (0.10 %) | 1.2179 / 1.2191 |

![Lowest PUE against lowest total energy](results/stage14/lowest_pue_or_lowest_total.png)

**The two goals are not the same, but here the difference is very small.** In all three cases the plan with the lower PUE needs more energy. It is only 0.04 to 0.10 % more. In the low case this is not much more than the accuracy of the plan, which is about 2.5 MWh in a year.

That the inlet temperature may change at all matters more than the goal. An optimizer with a fixed 25 °C needs 10650 MWh. With 24 to 26 °C and the goal PUE it is 43 MWh less, and the goal total energy adds only 8 MWh.

The PUE can still lead to the wrong choice. The simple rule at 26 °C has a slightly lower PUE than the optimizer at 25 °C (1.227 and 1.228), but needs 38 MWh more. The same happens with the weather of 2024, with 43 MWh more.

### How much of the cooling saving is real?

| Compared with the baseline | Less for cooling | More for the servers | Total saved | Part that is left | Low to high case |
|---|---|---|---|---|---|
| Simple rule | 511 MWh | 1.7 MWh | 509 MWh | 99.6 % | 99.6 to 99.7 % |
| Optimizer, fixed 25 °C | 584 MWh | 2.0 MWh | 582 MWh | 99.6 % | 99.6 to 99.7 % |
| Optimizer for lowest PUE | 667 MWh | 38.3 MWh | 625 MWh | 93.8 % | 92.7 to 94.9 % |
| Optimizer for lowest total energy | 660 MWh | 24.9 MWh | 633 MWh | 95.9 % | 95.6 to 96.3 % |

The other loads grow a little with the power of the servers, so the numbers do not add up exactly.

At a fixed 25 °C nearly the whole saving is real, because the baseline has the same temperature. The optimizers with a free temperature save more cooling energy by running the hall warmer, and 4 to 7 % of this goes back into the servers.

### The best server inlet temperature

![Server inlet that each goal chooses](results/stage14/best_server_inlet.png)

The goal lowest PUE stays at 26 °C nearly all the time. The goal lowest total energy depends on the weather (wet-bulb temperature, roughly the lowest temperature a cooling tower can reach):

- **Frost, below about 0 °C: 24 °C.** Free cooling does all the work anyway. Warmer air saves little pump and fan power and costs more in the servers. Here the choice of the goal matters most.
- **Mild, about 4 to 18 °C: 26 °C.** Warmer air lets free cooling do more of the work. This saves more than the servers cost, so both goals want the same.
- **Very hot, about 21 °C and above: 24 °C.** Free cooling helps little. The differences are small.

This is the same in both weather years. In Frankfurt the wet-bulb temperature is between 3 and 18 °C in about 80 % of the hours, where both goals want nearly the same. This is why the result changes so little. In a colder or hotter climate the difference could be larger, but this was not calculated.

If only one fixed temperature is possible, 26 °C is best for the simple rule in all three cases and both years. In mild weather the best value is at the edge of the allowed range, so it could be even higher without the margin of 1 °C.

### The same settings in a second weather year

The margin and the start costs of the optimizer were chosen with days of 2025, the year that is reported above. A control can look good only because it was tuned on the year that is used to judge it. So everything was calculated again with the weather of 2024, which was never used before. No setting was changed. The first number is 2025, the second 2024:

| | Total energy | Total saved | Cooling saved | PUE | No chiller |
|---|---|---|---|---|---|
| Baseline | 11231 / 11279 MWh | | | 1.295 / 1.297 | 354.5 / 306 h |
| Simple rule | 10722 / 10820 MWh | 4.5 / 4.1 % | 27.4 / 24.4 % | 1.236 / 1.244 | 2107 / 1549 h |
| Optimizer, fixed 25 °C | 10650 / 10741 MWh | 5.2 / 4.8 % | 31.3 / 28.6 % | 1.228 / 1.235 | 3346 / 2904 h |
| Optimizer for lowest PUE | 10606 / 10692 MWh | 5.6 / 5.2 % | 35.7 / 33.3 % | 1.218 / 1.224 | 3858 / 3478 h |
| Optimizer for lowest total energy | 10598 / 10685 MWh | 5.6 / 5.3 % | 35.3 / 33.0 % | 1.219 / 1.225 | 3862 / 3482.5 h |

![Both weather years](results/stage13/both_years.png)

**The results hold in the second year, but the simple rule and the optimizer save 2 to 3 percentage points less cooling energy.** The goal lowest PUE needs 0.04 to 0.09 % more total energy than the goal lowest total energy, nearly as in 2025. The advantage of the optimizer over the simple rule does not come from tuning on 2025: for the goal total energy it is 124 MWh in 2025 and 135 MWh in 2024.

The reason for the smaller savings is the weather. The mean wet-bulb temperature was 8.71 °C in 2025 and 9.65 °C in 2024. February, March and May were 2 to 5 °C warmer. So there were fewer hours for free cooling.

![Why the years differ](results/stage13/why_the_years_differ.png)

At the same wet-bulb temperature the plant needs nearly the same power in both years (right). To check this, the power of 2025 at each temperature was combined with the hours of 2024. This gives 1266 MWh of cooling energy for the goal lowest total energy, and the real run gave 1266 MWh. For the other controls the difference is at most 4.1 MWh.

2024 is a leap year with 24 hours more. This is about 0.3 % of the energy and is not removed from the table.

### What does the condenser water minimum cost?

A chiller can fail when its condenser water is too cold. This happens when free cooling and a chiller run together: the tower then makes the water as cold as possible. The mixing valve sends a part of the warm water from the condenser outlet back to the inlet. This part does not flow through the tower and the free cooling heat exchanger, so there is less free cooling. All results above include the valve. Without it, the plant would need this much less (2025 / 2024):

| | Chiller water below 18.3 °C without the valve, 2025 | Cooling energy for the valve | Total energy for the valve |
|---|---|---|---|
| Baseline | 0 h | 0 | 0 |
| Simple rule | 3326 h | 22.8 / 24.5 MWh | 22.8 / 24.5 MWh |
| Optimizer, fixed 25 °C | 2059 h | 6.6 / 7.5 MWh | 6.7 / 7.7 MWh |
| Optimizer for lowest PUE | 890 h | 2.6 / 2.5 MWh | 2.6 / 2.5 MWh |
| Optimizer for lowest total energy | 881.5 h | 1.9 / 2.2 MWh | 2.2 / 2.5 MWh |

With the valve the chillers never get water below 18.8 °C, which is its setpoint. The optimizer pays less than the simple rule, because it knows the valve and runs without a chiller in more hours. The values of the last two rows are as small as the accuracy of the plan (about 2.5 MWh in a year), so they only say that the cost is very small. The baseline pays nothing: it never runs free cooling and a chiller together.

The valve was also tested on the PLC program in TwinCAT. Right: the valve is stuck. After five minutes below the minimum the PLC stops free cooling and the water gets warm again before a chiller trips.

![Mixing valve on the PLC](results/stage12/mixing_valve.png)

### When something fails

All five scenarios ran with TwinCAT and the weather of both years (2025 / 2024). The hall was held at 25 °C. No limit was broken.

| Scenario | What happened | Highest server inlet |
|---|---|---|
| Chiller trip, hot afternoon | next chiller runs after 26 s, water stable again after 814 / 899 s | 25.1 / 25.1 °C |
| Pump trip, hot afternoon | standby pump gets its start command after 2 s | 25.1 / 25.1 °C |
| Hottest day of the year | second chiller started 4 / 3 times as planned | 25.4 / 25.4 °C |
| Optimizer stops for one hour | PLC goes on alone with safe setpoints | 25.1 / 25.1 °C |
| Winter night | free cooling only, no chiller | 25.2 / 25.2 °C |

![Chiller trip](results/stage7/chiller_trip.png)

### How much do the assumptions matter?

The plant sizes are assumed, so the saving is not a general number. Here one assumption at a time was changed and the year 2025 was calculated again in hourly steps. This table is from an earlier state of the project: without the mixing valve, except in its own row, and without extra server power. It was done for the baseline and the simple rule, not for the optimizer, because each case would need a new power table and a new optimizer year.

| Changed assumption | Baseline 10 °C | Simple rule 12 °C | Saving | PUE baseline / rule |
|---|---|---|---|---|
| **As in the project** | 1864 MWh | 1327 MWh | 28.8 % | 1.296 / 1.234 |
| IT load 700 kW instead of 1000 kW | 1566 MWh | 1064 MWh | 32.1 % | 1.339 / 1.256 |
| IT load 850 kW | 1705 MWh | 1142 MWh | 33.0 % | 1.312 / 1.236 |
| Weaker cooling tower, 6 K approach instead of 4 K | 1964 MWh | 1564 MWh | 20.4 % | 1.307 / 1.261 |
| Free cooling heat exchanger 30 % smaller | 1889 MWh | 1367 MWh | 27.7 % | 1.299 / 1.238 |
| Hall coils 15 % smaller | 1898 MWh | 1566 MWh | 17.5 % | 1.300 / 1.261 |
| 5 % of the hot air flows back to the servers instead of 15 % | 1861 MWh | 1258 MWh | 32.4 % | 1.295 / 1.226 |
| 20 % of the hot air flows back | 1867 MWh | 1370 MWh | 26.6 % | 1.296 / 1.239 |
| Hall fans 25 kW instead of 50 kW | 1618 MWh | 1069 MWh | 33.9 % | 1.267 / 1.204 |
| Hall fans 80 kW | 2166 MWh | 1641 MWh | 24.2 % | 1.331 / 1.270 |
| Chiller COP 5.5 instead of 6.74 | 2122 MWh | 1442 MWh | 32.0 % | 1.326 / 1.247 |
| Condenser water of the chillers kept at 18.3 °C or above | 1864 MWh | 1335 MWh | 28.4 % | 1.296 / 1.235 |
| Other loads 5 % of the IT load instead of 8 % | 1864 MWh | 1327 MWh | 28.8 % | 1.266 / 1.204 |
| Other loads 12 % | 1864 MWh | 1327 MWh | 28.8 % | 1.336 / 1.274 |

The saving of the simple rule stays between 17.5 and 33.9 %. The size of the cooling tower and of the hall coils matters most, because both decide how often free cooling can do the work. The PUE of the rule stays below 1.3 in all cases, the PUE of the baseline does not.

The baseline is strict: it uses free cooling only below -2 °C outdoor temperature. A site that already uses more free cooling would save less.

### Dashboard

![Normal operation with free cooling and one chiller](results/stage8/normal_operation.jpg)

The top bar shows the total energy, the total power and the extra power of the server fans next to the PUE. The table at the lower right has the year results.

## Limitations

- This is a simulated plant, not a real one. The IT load, the plant sizes and the PLC times are assumptions.
- The extra power of the servers in warm air comes from published measurements at other sites, not from this hall. The slope is from one source and the starting point of 24 °C from another. The model does not include that faster server fans also move more air. The difference between the two goals depends directly on these values.
- The result is for the weather of Frankfurt. In another climate the two goals can be further apart.
- The optimizer may only use 24 to 26 °C. In mild weather it always chooses the upper end, so the best temperature could be higher.
- The year results use a steady state model and the Python copy of the PLC limits. Eight days, four in each year, were also calculated with the live plant model, and both differed by at most 1.2 %. This was done for the first goal at a fixed 25 °C, for 2025 without the mixing valve.
- The scenarios and the dashboard use the optimizer with a fixed 25 °C. That the PLC follows a changing inlet setpoint from the optimizer was tested on one cold night.
- The server hall has one mixed air temperature, no hot spots.
- The minimum of 18.3 °C is a default value from a manual, not a limit given for this chiller data. The times for alarm (5 minutes) and trip (15 minutes) are assumptions. The mixing valve has no pump of its own, and another pipe layout would give another cost.
- If the mixing valve is stuck in frost, below about 3 °C wet-bulb temperature, one or two chillers still trip before the water is warm enough. The standby chiller, or free cooling alone, then cools the hall.
- The PLC does not notice a wrong sensor. In a test with a condenser water sensor that always showed too cold water, all chillers tripped and the hall reached 38.5 °C.
- In the scenarios sensors never fail, and only one fault at a time was tested. The tower fan has no standby.
- The chiller curves are used outside their published range when the chilled water is warmer than 12.8 °C.
- The table of changed assumptions was calculated only with the weather of 2025, and not for the two goals.
- Water use of the cooling tower is not calculated.

## Next steps

- Compare the two goals in a colder and a hotter climate, where they should be further apart.
- Use the goal lowest total energy also in the scenarios and the dashboard.
- Detect broken sensors in the PLC.
- Use electricity prices as a second goal, so that the tank also saves cost.
- Run the PLC program on a real-time runtime and measure the cycle times.

## How to run it

### With Docker, without TwinCAT

```
docker compose up --build
```

Then open `http://localhost:8060`. The first build takes longer, because the power table for the optimizer is calculated. The tests run with `docker compose run --rm tests`.

Plant, optimizer and dashboard run in one container, because they are one program: they exchange values in every step. The container uses the Python copy of the PLC.

### On Windows, with TwinCAT

You need Python and TwinCAT 3.1 Build 4026 with the packages `TwinCAT.Standard.XAE` and `TC170x.UsermodeRuntime.XAR`.

1. `pip install -r requirements.txt`
2. Open `twincat/CoolingPlant.sln` and create the 7-day trial licence under SYSTEM > License.
3. `powershell -ExecutionPolicy Bypass -File twincat\build_and_load.ps1 -Load` builds the PLC program and loads it. It prints the AMS Net ID of the runtime.
4. Set the environment variable `TWINCAT_AMS_NET_ID` to this address.
5. `python -m dashboard.server`, then open `http://localhost:8060`. Stop the container first, both use the same port.

With `--copy` the same command works without TwinCAT, also on Linux.

### Why the container is not connected to TwinCAT

Python talks to TwinCAT over its own protocol, ADS. On Windows the ADS router of TwinCAT is on the same computer, so the Python program finds the PLC with its AMS Net ID alone. A container counts as another computer. It would need its own AMS Net ID, a route in TwinCAT that allows it, and an open port 48898 in the Windows firewall. This was not done or tested here. The simple way is the one above: with TwinCAT, run the Python program directly on Windows.

### Tests and reports

- `pytest -m "not twincat"`: Python only, as on GitHub
- `pytest -m twincat`: on the PLC
- `python -m live.scenarios chiller_trip --speed 30`: one scenario without the dashboard
- `python sensitivity_report.py`: changes one assumption at a time
- `python stage14_report.py` makes the plots of this page again from the stored years.
- `python stage4_report.py` and the other report files make the tables and pictures of each stage again. The commands for the year runs are in the [notes](docs/stages.md).
