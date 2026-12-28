"""Stage 13 results: the same controls with the weather of a second year.

The settings of the optimizer were chosen with days of 2025. The year 2024 was
never used for that, so it is an independent test. No setting was changed.
All results here are with the minimum condenser water temperature (Stage 12).

Run: python -m control.optimizer_run 2024 2025    first, it calculates the optimizer years (very long)
     python stage13_report.py               tables and plots in results/stage13
     python stage13_report.py --minimum     cost of the condenser water minimum, needs years without the valve
     python stage13_report.py --days        four sample days on the live plant
     python stage13_report.py --plc         the failure scenarios with weather of 2024 on TwinCAT
"""

import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import settings
from control.live_check import day_inputs, run_live_day
from control.optimizer_run import RUNS_WITH_MINIMUM, RUNS_WITHOUT_MINIMUM, load_year, run_optimizer
from control.plc_limits import CONDENSER_SETPOINT_C
from control.simple_rule import run_simple_rule
from control.year_run import run_baseline, year_inputs
from stage2_report import BLUE, INK, MUTED, ORANGE, style
from stage6_report import key_numbers

OUTPUT = Path("results/stage13")
YEARS = (2024, 2025)
COLORS = {2024: ORANGE, 2025: BLUE}
CASES = {"none": 0.0, **settings.SERVER_FAN_SENSITIVITY_PER_K}
# (control, case): without extra server power as in Stage 6, with it as in Stages 10 and 11
CONTROLS = [("baseline_10c", case) for case in CASES] + [("baseline_12c", case) for case in CASES]
CONTROLS += [(f"simple_rule_{inlet}c", case) for inlet in (24, 25, 26) for case in CASES]
CONTROLS += [(name, "none") for name in ("perfect_forecast", "forecast_error", "perfect_no_tank")]
CONTROLS += [(name, case) for name in ("server_fans", "lowest_cooling", "lowest_total")
             for case in settings.SERVER_FAN_SENSITIVITY_PER_K]
NAMES = {
    "baseline_10c": "Baseline, 10 °C water",
    "baseline_12c": "Baseline, 12 °C water",
    "simple_rule_25c": "Simple rule, 12 °C water",
    "server_fans": "Optimizer, fixed 25 °C",
    "lowest_cooling": "Optimizer for lowest PUE",
    "lowest_total": "Optimizer for lowest total energy",
}
WITHOUT_MINIMUM = [("baseline_10c", "middle"), ("simple_rule_25c", "middle"), ("forecast_error", "none"),
                   ("server_fans", "middle"), ("lowest_cooling", "middle"), ("lowest_total", "middle")]

SAMPLE_DAYS = ["2024-01-15", "2024-04-15", "2024-07-15", "2024-10-15"]
# The hot day is again the one with the highest mean wet-bulb temperature. The
# other two have the same date as in 2025.
BEGIN_2024 = {
    "chiller_trip": "2024-08-13 12:00", "pump_trip": "2024-08-13 12:00", "heatwave": "2024-08-13 00:00",
    "optimizer_stops": "2024-04-15 10:00", "winter_night": "2024-01-13 20:00",
}


def control_year(control, case, weather_year, with_minimum=True):
    """The year of one control. Returns its rows and the length of a step in hours."""
    settings.CONDENSER_SETPOINT_C = CONDENSER_SETPOINT_C if with_minimum else None
    if control.startswith("baseline"):
        supply_c = float(control[-3:-1])
        inputs = year_inputs(weather_year=weather_year)
        return run_baseline(inputs, supply_c, fan_sensitivity=CASES[case])[0], settings.TIME_STEP_H
    if control.startswith("simple_rule"):
        inputs = year_inputs(1.0, weather_year)
        return run_simple_rule(inputs, 12.0, CASES[case], inlet_setpoint_c=float(control[-3:-1])), 1.0
    folder = RUNS_WITH_MINIMUM if with_minimum else RUNS_WITHOUT_MINIMUM
    if weather_year != settings.WEATHER_YEAR:
        folder = folder / str(weather_year)
    return load_year(control if case == "none" else f"{control}_{case}", folder), settings.TIME_STEP_H


def yearly_numbers(task):
    """Yearly numbers of one control."""
    year, step_h = control_year(*task)
    hours = len(year_inputs(1.0, task[2]))
    assert len(year) * step_h == hours, f"{task} has not all time steps"
    numbers = key_numbers(year, step_h)
    numbers["hours"] = hours
    numbers["mean_cooling_kw"] = year["cooling_power_kw"].mean()
    numbers["hours_without_chiller"] = (year["chillers_on"] == 0).sum() * step_h
    # Only while the chillers have work, as in Stage 12.
    chiller = (year["chillers_on"] > 0) & (year["chiller_cooling_kw"] > 1.0)
    numbers["lowest_condenser_water_c"] = year["condenser_in_c"][chiller].min()
    numbers["hours_mixing_valve_open"] = (
        (year["mixing_share"] > 0).sum() * step_h if "mixing_share" in year else 0.0)
    return numbers


def table_of(tasks, names):
    with ProcessPoolExecutor(max_workers=3) as pool:
        table = pd.DataFrame(list(pool.map(yearly_numbers, tasks)),
                             index=pd.MultiIndex.from_tuples(tasks, names=names))
    return table


def add_savings(table):
    """What each control saves in the same case and year against three simple controls."""
    for base in ("baseline_10c", "baseline_12c", "simple_rule_25c"):
        for kind in ("cooling", "total"):
            saved = table.index.map(lambda i: table.loc[(base, *i[1:]), f"{kind}_mwh"]) - table[f"{kind}_mwh"]
            table[f"{kind}_saved_mwh_against_{base}"] = saved
            table[f"{kind}_saved_percent_against_{base}"] = 100 * saved / (saved + table[f"{kind}_mwh"])
    return table


def by_wet_bulb(control, case, weather_year):
    """Mean cooling power and hours for each degree of wet-bulb temperature."""
    year, step_h = control_year(control, case, weather_year)
    group = year.groupby(year["wet_bulb_c"].round())["cooling_power_kw"]
    return pd.DataFrame({"cooling_kw": group.mean(), "hours": group.size() * step_h})


def explain_difference(table):
    """How much of the difference between the years comes from the wet-bulb temperature?

    The power that a control needed at each temperature in 2025 is used with the
    hours of 2024. When the result is close to the real 2024, the weather is the
    reason for the difference, and not something in the control.
    """
    rows, curves = [], {}
    for control in ("baseline_10c", "simple_rule_25c", "server_fans", "lowest_total"):
        old, new = (by_wet_bulb(control, "middle", year) for year in (2025, 2024))
        curves[control] = {2025: old, 2024: new}
        # Temperatures that 2025 did not have take the nearest one.
        power_kw = np.interp(new.index, old.index, old["cooling_kw"])
        mwh = table["cooling_mwh"].xs((control, "middle"), level=("control", "case"))
        rows.append({"control": control, "cooling_2025_mwh": mwh[2025], "cooling_2024_mwh": mwh[2024],
                     "expected_2024_from_weather_mwh": (power_kw * new["hours"]).sum() / 1000})
    return pd.DataFrame(rows).set_index("control"), curves


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUTPUT / name, dpi=130, facecolor="white")
    plt.close(fig)


def plot_years(table):
    """Cooling energy of each control in both years, middle case."""
    rows = table.xs("middle", level="case")
    fig, ax = plt.subplots(figsize=(10, 5))
    for shift, year in ((-0.19, 2024), (0.19, 2025)):
        values = [rows.loc[(control, year), "cooling_mwh"] for control in NAMES]
        ax.barh(np.arange(len(NAMES)) + shift, values, height=0.34, color=COLORS[year], label=str(year))
        for y, control in enumerate(NAMES):
            row = rows.loc[(control, year)]
            ax.text(row["cooling_mwh"] + 15, y + shift, f"{row['cooling_mwh']:.0f}, PUE {row['yearly_pue']:.3f}",
                    va="center", color=INK, fontsize=9)
    ax.set_yticks(range(len(NAMES)), NAMES.values())
    ax.invert_yaxis()
    ax.set_xlim(0, 2350)
    style(ax, "Cooling energy of one year in MWh, with 0.425 % extra server power per °C", "")
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color="#e7e7e7", linewidth=0.8)
    ax.tick_params(axis="y", labelcolor=INK)
    ax.legend(frameon=False, ncols=2, loc="upper center", bbox_to_anchor=(0.4, -0.07), labelcolor=INK)
    save(fig, "both_years.png")


def plot_reason(curves):
    """Left: hours at each temperature. Right: cooling power at each temperature."""
    fig, (left, right) = plt.subplots(1, 2, figsize=(12.5, 4.8))
    for year in YEARS:
        hours = curves["lowest_total"][year]["hours"]
        left.plot(hours.index, hours, color=COLORS[year], linewidth=2, label=str(year))
        for control in ("baseline_10c", "lowest_total"):
            power = curves[control][year]
            power = power[power["hours"] >= 10]["cooling_kw"]     # rare temperatures jump too much
            right.plot(power.index, power, color=COLORS[year], linewidth=2)
    style(left, "How often each temperature occurs", "Hours in the year")
    left.set_ylim(0, None)
    style(right, "What the plant needs at this temperature", "Mean cooling power in kW")
    right.set_ylim(0, None)
    middle = curves["baseline_10c"][2025]["cooling_kw"]
    right.text(10, middle.loc[10.0] + 14, NAMES["baseline_10c"], ha="center", color=INK, fontsize=9)
    right.text(4, 74, NAMES["lowest_total"], ha="left", color=INK, fontsize=9)
    for ax in (left, right):
        ax.set_xlabel("Wet-bulb temperature in °C", color=MUTED)
    fig.legend(*left.get_legend_handles_labels(), frameon=False, ncols=2, loc="lower center", labelcolor=INK)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.savefig(OUTPUT / "why_the_years_differ.png", dpi=130, facecolor="white")
    plt.close(fig)


def weather_table():
    """The weather of both years, for each month and the whole year."""
    parts = {}
    for year in YEARS:
        inputs = year_inputs(1.0, year)
        months = inputs[["temp_c", "wet_bulb_c"]].groupby(inputs.index.month).mean()
        months.loc["year"] = inputs[["temp_c", "wet_bulb_c"]].mean()
        parts[year] = months
    return pd.concat(parts, axis=1)


def year_report():
    tasks = [(control, case, year) for control, case in CONTROLS for year in YEARS]
    table = add_savings(table_of(tasks, ["control", "case", "weather_year"]))
    table.round(4).to_csv(OUTPUT / "yearly_results.csv")
    columns = ["cooling_mwh", "mean_cooling_kw", "server_fan_extra_mwh", "total_mwh", "yearly_pue",
               "hours_without_chiller", "free_cooling_share_of_cooling", "mean_server_inlet_c",
               "highest_server_inlet_c", "largest_missing_cooling_kw", "lowest_condenser_water_c",
               "cooling_saved_percent_against_baseline_10c", "cooling_saved_percent_against_simple_rule_25c",
               "total_saved_percent_against_baseline_10c"]
    print(table[columns].round(3).to_string())
    weather = weather_table()
    weather.round(3).to_csv(OUTPUT / "weather_months.csv")
    print(weather.round(1).to_string())
    reason, curves = explain_difference(table)
    reason.round(3).to_csv(OUTPUT / "effect_of_the_weather.csv")
    print(reason.round(1).to_string())
    plot_years(table)
    plot_reason(curves)


def minimum_report():
    """Cost of the condenser water minimum in both years, as in Stage 12."""
    tasks = [(*control, year, minimum) for control in WITHOUT_MINIMUM for year in YEARS for minimum in (False, True)]
    table = table_of(tasks, ["control", "case", "weather_year", "with_minimum"])
    columns = ["cooling_mwh", "total_mwh"]
    without = table[columns].xs(False, level="with_minimum")
    cost = table[columns].xs(True, level="with_minimum") - without
    cost["cooling_percent"] = 100 * cost["cooling_mwh"] / without["cooling_mwh"]
    cost.round(4).to_csv(OUTPUT / "cost_of_the_minimum.csv")
    print(cost.round(3).to_string())


def live_day(task):
    """One sample day of 2024 on the live plant, next to the simple steps of the year run, as in Stage 6."""
    date, controller = task
    inputs = day_inputs(year_inputs(weather_year=2024), date)
    result = run_live_day(inputs, controller)
    if controller == "baseline":
        steps = run_baseline(inputs)[0]
    else:
        steps = run_optimizer(inputs, forecast_error=True)
    # The first 8 steps are the start, then the 96 steps of the day.
    result["cooling_kwh_in_15_minute_steps"] = steps["cooling_power_kw"].iloc[8:104].sum() * settings.TIME_STEP_H
    return {"date": date, "controller": controller, **result}


def days_report():
    tasks = [(date, controller) for date in SAMPLE_DAYS for controller in ("baseline", "optimizer")]
    with ProcessPoolExecutor(max_workers=3) as pool:
        table = pd.DataFrame(pool.map(live_day, tasks)).set_index(["date", "controller"])
    table.round(2).to_csv(OUTPUT / "live_days_2024.csv")
    print(table.round(1).to_string())


def plc_report():
    from live.scenarios import SCENARIOS, make_control, run_scenario
    rows = []
    for name, begin in BEGIN_2024.items():
        SCENARIOS[name] = replace(SCENARIOS[name], begin=begin)
        # A new connection starts the PLC program fresh. Otherwise it still knows
        # the trips and running units of the scenario before.
        control = make_control(use_copy=False)
        try:
            summary, messages, _ = run_scenario(name, control)
        finally:
            control.close()
        messages.to_csv(OUTPUT / f"scenario_{name}_messages.csv", index=False)
        rows.append(summary)
    table = pd.DataFrame(rows).set_index("scenario")
    table.to_csv(OUTPUT / "scenarios_2024_twincat.csv")
    print(table.to_string())


if __name__ == "__main__":
    OUTPUT.mkdir(parents=True, exist_ok=True)
    reports = {"--minimum": minimum_report, "--days": days_report, "--plc": plc_report}
    reports.get(sys.argv[-1], year_report)()
