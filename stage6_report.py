"""Stage 6 results: the optimizer compared with the baseline.

Run: python -m control.optimizer_run   first, it calculates the year (long)
     python stage6_report.py           tables and plots in results/stage6
     python stage6_report.py --live    sample days on the live plant
"""

import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import settings
from control.live_check import day_inputs, run_live_day
from control.optimizer_run import load_year
from control.simple_rule import run_simple_rule
from control.year_run import run_baseline, summary, year_inputs
from stage2_report import AQUA, BLUE, INK, MUTED, NO_COOLING, ORANGE, style

OUTPUT = Path("results/stage6")
SAMPLE_DAYS = ["2025-01-15", "2025-04-15", "2025-07-15", "2025-10-15"]
PLOT_DAYS = ("2025-04-14", "2025-04-16")


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUTPUT / name, dpi=130, facecolor="white")
    plt.close(fig)


def key_numbers(year, step_h=settings.TIME_STEP_H):
    """Numbers of one year run, with the hours in each way of cooling."""
    numbers = summary(year, step_h)
    # The valve can be open while it does almost nothing, so only hours in which
    # free cooling gives at least 10 % of the cooling are counted here.
    share = year["free_cooling_kw"] / (year["free_cooling_kw"] + year["chiller_cooling_kw"])
    numbers["hours_free_cooling_over_10_percent"] = (share > 0.1).sum() * step_h
    numbers["free_cooling_share_of_cooling"] = (
        year["free_cooling_kw"].sum() / (year["free_cooling_kw"] + year["chiller_cooling_kw"]).sum())
    free = year["free_cooling_on"].astype(bool)
    chillers = year["chillers_on"]
    numbers["hours_only_free_cooling"] = (free & (chillers == 0)).sum() * step_h
    numbers["hours_free_cooling_with_chiller"] = (free & (chillers > 0)).sum() * step_h
    numbers["hours_1_chiller_no_free_cooling"] = (~free & (chillers == 1)).sum() * step_h
    numbers["hours_2_chillers_no_free_cooling"] = (~free & (chillers == 2)).sum() * step_h
    numbers["chiller_starts"] = chillers.diff().clip(lower=0).sum()
    numbers["mean_server_inlet_c"] = year["server_inlet_c"].mean()
    if "tank_flow_m3_per_h" in year:
        flow = year["tank_flow_m3_per_h"]
        numbers["mean_chw_supply_c"] = year["chw_supply_c"].mean()
        numbers["tank_discharged_m3"] = -flow.clip(upper=0).sum() * step_h
        numbers["tank_full_discharges"] = numbers["tank_discharged_m3"] / settings.TANK_VOLUME_M3
        numbers["hours_tank_charging"] = (flow > 0.5).sum() * step_h
        numbers["hours_tank_discharging"] = (flow < -0.5).sum() * step_h
        numbers["steps_with_chiller_added_by_plc"] = (year["chillers_added_by_plc"] > 0).sum()
    return numbers


def plot_months(baseline, optimized):
    months = [year["cooling_power_kw"].groupby(year.index.month).sum() * settings.TIME_STEP_H / 1000
              for year in (baseline, optimized)]
    names = [pd.Timestamp(2025, m, 1).strftime("%b") for m in range(1, 13)]
    x = np.arange(12)
    fig, ax = plt.subplots(figsize=(10, 4.8))
    ax.bar(x - 0.2, months[0], width=0.36, color=NO_COOLING, label="Baseline, fixed 10 °C")
    ax.bar(x + 0.2, months[1], width=0.36, color=BLUE, label="Optimizer, forecast with error")
    for i in range(12):
        saved = 100 * (1 - months[1].iloc[i] / months[0].iloc[i])
        ax.text(i + 0.2, months[1].iloc[i] + 2, f"−{saved:.0f}%", ha="center", color=INK, fontsize=9)
    ax.set_xticks(x, names)
    style(ax, "Cooling energy per month", "Electric energy in MWh")
    ax.legend(frameon=False, ncols=2, loc="upper center", bbox_to_anchor=(0.5, -0.07), labelcolor=INK)
    save(fig, "cooling_energy_per_month.png")
    table = pd.DataFrame({"baseline_mwh": months[0], "optimizer_mwh": months[1]})
    table["saved_percent"] = 100 * (1 - table["optimizer_mwh"] / table["baseline_mwh"])
    table.index.name = "month"
    table.round(3).to_csv(OUTPUT / "months.csv")
    return table


def simple_rule_numbers(supply_c):
    """Hourly steps, which is accurate enough and four times shorter."""
    return key_numbers(run_simple_rule(year_inputs(step_h=1.0), supply_c), step_h=1.0)


def plot_controls(table):
    """Where the saving comes from: one bar for each control."""
    bars = [
        ("Baseline, fixed 10 °C", "baseline_10c", NO_COOLING),
        ("Baseline, fixed 12 °C", "baseline_12c", NO_COOLING),
        ("Simple rule with partial\nfree cooling, fixed 12 °C", "simple_rule_12c", NO_COOLING),
        ("Optimizer without tank", "optimizer_perfect_no_tank", BLUE),
        ("Optimizer, forecast with error", "optimizer_forecast_error", BLUE),
    ]
    fig, ax = plt.subplots(figsize=(10, 3.8))
    for y, (label, name, color) in enumerate(bars):
        value = table.loc["cooling_mwh", name]
        ax.barh(y, value, height=0.58, color=color)
        ax.text(value + 15, y, f"{value:.0f}", va="center", color=INK, fontsize=10)
    ax.set_yticks(range(len(bars)), [b[0] for b in bars])
    ax.invert_yaxis()
    style(ax, "Cooling energy of one year in MWh", "")
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color="#e7e7e7", linewidth=0.8)
    ax.tick_params(axis="y", labelcolor=INK)
    save(fig, "where_the_saving_comes_from.png")


def plot_days(baseline, optimized):
    """Three days in April: what the optimizer decides and why."""
    b = baseline.loc[PLOT_DAYS[0]:PLOT_DAYS[1]]
    o = optimized.loc[PLOT_DAYS[0]:PLOT_DAYS[1]]
    fig, axes = plt.subplots(5, 1, figsize=(10, 11.5), sharex=True)
    axes[0].plot(o.index, o["wet_bulb_c"], color=INK, linewidth=1.6)
    style(axes[0], "Wet-bulb temperature outside", "°C")
    axes[1].step(o.index, o["chillers_on"], where="post", color=BLUE, linewidth=1.8, label="Optimizer")
    axes[1].step(b.index, b["chillers_on"], where="post", color=NO_COOLING, linewidth=1.8, label="Baseline")
    axes[1].fill_between(o.index, 0, 2.2, where=o["free_cooling_on"].astype(bool), step="post",
                         color=AQUA, alpha=0.18, linewidth=0, label="Optimizer uses free cooling")
    axes[1].set_yticks([0, 1, 2])
    style(axes[1], "Chillers running", "Number")
    axes[1].legend(frameon=False, ncols=3, loc="lower right", bbox_to_anchor=(1, 1), labelcolor=INK)
    axes[2].step(o.index, o["chw_supply_c"], where="post", color=BLUE, linewidth=1.8)
    axes[2].step(b.index, np.full(len(b), settings.BASELINE_CHW_SUPPLY_C), where="post",
                 color=NO_COOLING, linewidth=1.8)
    style(axes[2], "Chilled water supply temperature", "°C")
    axes[3].plot(o.index, o["tank_cold_m3"], color=ORANGE, linewidth=1.8)
    axes[3].set_ylim(0, settings.TANK_VOLUME_M3)
    style(axes[3], "Cold water in the tank (only the optimizer uses it)", "m³")
    axes[4].step(o.index, o["cooling_power_kw"], where="post", color=BLUE, linewidth=1.8)
    axes[4].step(b.index, b["cooling_power_kw"], where="post", color=NO_COOLING, linewidth=1.8)
    axes[4].set_ylim(0, None)
    style(axes[4], "Electric power for cooling", "kW")
    axes[4].xaxis.set_major_locator(mdates.HourLocator(byhour=[0, 12]))
    axes[4].xaxis.set_major_formatter(mdates.DateFormatter("%d %b\n%H:%M"))
    axes[4].set_xlabel("UTC", color=MUTED)
    save(fig, "three_days_in_april.png")


def live_day(task):
    """One sample day on the live plant, next to the simple steps of the year run."""
    date, controller = task
    from control.optimizer_run import run_optimizer
    inputs = day_inputs(year_inputs(), date)
    result = run_live_day(inputs, controller)
    if controller == "baseline":
        steps = run_baseline(inputs)[0]
    else:
        steps = run_optimizer(inputs, forecast_error=True)
    result["cooling_kwh_in_15_minute_steps"] = steps["cooling_power_kw"].iloc[8:104].sum() * settings.TIME_STEP_H
    return {"date": date, "controller": controller, **result}


def live_report():
    tasks = [(date, c) for date in SAMPLE_DAYS for c in ("baseline", "optimizer")]
    with ProcessPoolExecutor(max_workers=3) as pool:
        table = pd.DataFrame(pool.map(live_day, tasks)).set_index(["date", "controller"])
    table.round(2).to_csv(OUTPUT / "live_days.csv")
    print("Sample days on the live plant, controlled by the Python copy of the PLC")
    print(table.round(1).to_string())


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    if "--live" in sys.argv:
        live_report()
        return
    inputs = year_inputs()
    years = {
        "baseline_10c": run_baseline(inputs)[0],
        "baseline_12c": run_baseline(inputs, chw_supply_c=12.0)[0],
        "optimizer_perfect_forecast": load_year("perfect_forecast"),
        "optimizer_forecast_error": load_year("forecast_error"),
        "optimizer_perfect_no_tank": load_year("perfect_no_tank"),
    }
    for name, year in years.items():
        assert len(year) == len(inputs), f"{name} has not all time steps"
    table = pd.DataFrame({name: key_numbers(year) for name, year in years.items()})
    supply_temps_c = (10.0, 12.0, 14.0)
    with ProcessPoolExecutor(max_workers=3) as pool:
        for supply_c, numbers in zip(supply_temps_c, pool.map(simple_rule_numbers, supply_temps_c)):
            table[f"simple_rule_{supply_c:.0f}c"] = numbers
    for base in ("baseline_10c", "baseline_12c", "simple_rule_12c"):
        saved = table.loc["cooling_mwh", base] - table.loc["cooling_mwh"]
        table.loc[f"saved_mwh_against_{base}"] = saved
        table.loc[f"saved_percent_against_{base}"] = 100 * saved / table.loc["cooling_mwh", base]
    table.round(4).to_csv(OUTPUT / "year.csv", index_label="name")
    print(table.round(3).to_string())
    plot_controls(table)
    print(plot_months(years["baseline_10c"], years["optimizer_forecast_error"]).round(1).to_string())
    plot_days(years["baseline_10c"], years["optimizer_forecast_error"])


if __name__ == "__main__":
    main()
