"""Stage 11 results: lowest PUE against lowest total energy.

The optimizer may now choose the server inlet temperature between 24 and 26 C. It
is run with two goals: lowest cooling energy (in practice the lowest PUE) and
lowest total energy with the extra power of the server fans.

Run: python -m control.optimizer_run   first, it calculates the optimizer years (long)
     python stage11_report.py          tables and plots in results/stage11
"""

from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import settings
from control.optimizer_run import load_year
from control.simple_rule import run_simple_rule
from control.year_run import run_baseline, summary, year_inputs
from optimizer.power_table import MODES
from plant.plant import plant_step
from stage2_report import BLUE, INK, MUTED, ORANGE, style

OUTPUT = Path("results/stage11")
CASES = settings.SERVER_FAN_SENSITIVITY_PER_K
CONTROLS = {
    "baseline_10c": "Baseline, 25 °C",
    "simple_rule_24c": "Simple rule, 24 °C",
    "simple_rule_25c": "Simple rule, 25 °C",
    "simple_rule_26c": "Simple rule, 26 °C",
    "optimizer_25c": "Optimizer, fixed 25 °C",
    "lowest_cooling": "Optimizer for lowest PUE",
    "lowest_total": "Optimizer for lowest total energy",
}

# For the map of the best temperature. Up to the recommended limit of 27 C, which
# is 1 K more than the plan may use.
MAP_WET_BULBS_C = np.arange(-10.0, 25.0, 1.0)
MAP_INLETS_C = np.arange(22.0, 27.01, 0.5)
MAP_SUPPLY_C = np.arange(8.0, 16.01, 1.0)


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUTPUT / name, dpi=130, facecolor="white")
    plt.close(fig)


def control_year(control, case):
    """The year of one control. Returns its rows and the length of a step in hours."""
    if control == "baseline_10c":
        return run_baseline(year_inputs(), 10.0, fan_sensitivity=CASES[case])[0], settings.TIME_STEP_H
    if control.startswith("simple_rule"):
        inlet_c = float(control[-3:-1])
        inputs = year_inputs(step_h=1.0)
        return run_simple_rule(inputs, 12.0, CASES[case], inlet_setpoint_c=inlet_c), 1.0
    name = "server_fans" if control == "optimizer_25c" else control
    return load_year(f"{name}_{case}"), settings.TIME_STEP_H


def key_numbers(task):
    """Yearly numbers of one control."""
    control, case = task
    year, step_h = control_year(control, case)
    assert len(year) * step_h == 8760, f"{control} {case} has not all time steps"
    numbers = summary(year, step_h)
    numbers = numbers[["total_mwh", "yearly_pue", "cooling_mwh", "server_fan_extra_mwh", "it_mwh", "other_mwh",
                       "free_cooling_hours", "highest_server_inlet_c", "largest_missing_cooling_kw"]]
    numbers["hours_without_chiller"] = (year["chillers_on"] == 0).sum() * step_h
    numbers["mean_server_inlet_c"] = year["server_inlet_c"].mean()
    return numbers


def best_at(wet_bulb_c):
    """For one outdoor temperature: the best settings for each inlet setpoint.

    Steady state with 1000 kW and without the tank. Settings where the hall cannot
    hold the setpoint are left out.
    """
    rows = []
    for case, sensitivity in CASES.items():
        for inlet_c in MAP_INLETS_C:
            for supply_c in MAP_SUPPLY_C:
                for chillers, free_cooling in MODES:
                    r = plant_step(1000, wet_bulb_c, supply_c, chillers, free_cooling,
                                   fan_sensitivity=sensitivity, inlet_setpoint_c=inlet_c)
                    if (r["missing_cooling_kw"] <= 0.5
                            and r["chiller_cooling_kw"] <= chillers * settings.CHILLER_RATED_KW
                            and abs(r["server_inlet_c"] - inlet_c) <= 0.01):  # the hall can hold it
                        rows.append((case, wet_bulb_c, inlet_c, r["server_inlet_c"], chillers, free_cooling,
                                     r["cooling_power_kw"], r["total_power_kw"], r["pue"]))
    names = ["case", "wet_bulb_c", "setpoint_c", "server_inlet_c", "chillers", "free_cooling",
             "cooling_kw", "total_kw", "pue"]
    table = pd.DataFrame(rows, columns=names)
    # For each setpoint keep the best water temperature and mode, once for each goal.
    group = table.groupby(["case", "wet_bulb_c", "setpoint_c"])
    return pd.concat([table.loc[group[goal].idxmin()].assign(goal=goal) for goal in ("total_kw", "pue", "cooling_kw")])


def inlet_by_weather_and_month(case):
    """Mean server inlet of both optimizer goals by outdoor temperature and month."""
    years = {name: load_year(f"{name}_{case}") for name in ("lowest_cooling", "lowest_total")}
    by_weather, by_month = {}, {}
    for name, year in years.items():
        by_weather[name] = year["server_inlet_c"].groupby(year["wet_bulb_c"].round()).mean()
        by_month[name] = year["server_inlet_c"].groupby(year.index.month).mean()
        extra = (year["total_power_kw"] - years["lowest_total"]["total_power_kw"]) * settings.TIME_STEP_H / 1000
        by_month[f"{name}_total_above_best_mwh"] = extra.groupby(year.index.month).sum()
    hours = years["lowest_total"].groupby(years["lowest_total"]["wet_bulb_c"].round()).size() * settings.TIME_STEP_H
    by_weather["hours"] = hours
    return pd.DataFrame(by_weather), pd.DataFrame(by_month)


def plot_pue_against_total(table):
    """Left: PUE and total energy of each control. Right: what the second goal changes."""
    fig, (left, right) = plt.subplots(1, 2, figsize=(12.5, 5), width_ratios=[1.15, 1])
    rows = table.xs("middle", level="case").drop("baseline_10c")
    label_at = {  # offset in points and side, so that no label covers another
        "simple_rule_24c": (-9, 0, "right"), "simple_rule_25c": (9, 0, "left"), "simple_rule_26c": (9, 0, "left"),
        "optimizer_25c": (9, 0, "left"), "lowest_cooling": (9, 9, "left"), "lowest_total": (9, -9, "left")}
    for control, row in rows.iterrows():
        color = {"lowest_cooling": BLUE, "lowest_total": ORANGE}.get(control, "#8c8c8c")
        left.scatter(row["yearly_pue"], row["total_mwh"], s=80, color=color, edgecolor="white", linewidth=1.5, zorder=3)
        x, y, side = label_at[control]
        left.annotate(CONTROLS[control], (row["yearly_pue"], row["total_mwh"]), (x, y), textcoords="offset points",
                      ha=side, va="center", color=INK, fontsize=9)
    style(left, "PUE and total energy in one year, middle case", "Total energy in MWh")
    left.set_xlabel("Yearly PUE (lower left is better)", color=MUTED)
    left.set_xlim(1.2155, 1.2475)
    left.set_ylim(10575, 10770)

    parts = [("Cooling", "cooling_mwh", BLUE), ("Extra server power", "server_fan_extra_mwh", ORANGE),
             ("Total energy", "total_mwh", INK)]
    change = table.xs("lowest_total", level="control") - table.xs("lowest_cooling", level="control")
    for i, (label, column, color) in enumerate(parts):
        places = np.arange(len(CASES)) + (i - 1) * 0.26
        values = change.loc[list(CASES), column].to_numpy(dtype=float)
        right.bar(places, values, width=0.23, color=color, label=label)
        for x, value in zip(places, values):
            right.text(x, value + (0.4 if value > 0 else -0.4), f"{value:+.1f}", ha="center",
                       va="bottom" if value > 0 else "top", color=INK, fontsize=9)
    right.axhline(0, color=MUTED, linewidth=0.8)
    style(right, "Goal total energy instead of lowest PUE", "Change in MWh per year")
    right.set_xticks(range(len(CASES)), [f"{name}, {100 * k:g} % per °C" for name, k in CASES.items()])
    right.set_ylim(-24, 13)
    right.legend(frameon=False, ncols=3, loc="lower center", labelcolor=INK, fontsize=9)
    save(fig, "lowest_pue_or_lowest_total.png")


def plot_best_inlet():
    """Server inlet that each goal chooses, by outdoor temperature and by month."""
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.6), sharey=True)
    for ax, kind in zip(axes, ("wet_bulb", "month")):
        cases = {case: pd.read_csv(OUTPUT / f"inlet_by_{kind}_{case}.csv", index_col=0) for case in CASES}
        for name, color in (("lowest_cooling", BLUE), ("lowest_total", ORANGE)):
            middle = cases["middle"][name]
            ax.fill_between(middle.index, cases["low"][name], cases["high"][name], color=color, alpha=0.2, linewidth=0)
            ax.plot(middle.index, middle, color=color, linewidth=2, label=CONTROLS[name])
        ax.set_ylim(23.8, 26.2)
    style(axes[0], "By outdoor temperature", "Mean server inlet in °C")
    axes[0].set_xlabel("Wet-bulb temperature in °C", color=MUTED)
    style(axes[1], "By month", "")
    axes[1].set_xticks(range(1, 13), ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"])
    fig.legend(*axes[0].get_legend_handles_labels(), frameon=False, ncols=2, loc="lower center", labelcolor=INK)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.savefig(OUTPUT / "best_server_inlet.png", dpi=130, facecolor="white")
    plt.close(fig)


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    tasks = [(control, case) for case in CASES for control in CONTROLS]
    with ProcessPoolExecutor(max_workers=3) as pool:
        numbers = list(pool.map(key_numbers, tasks))
        best = pd.concat(pool.map(best_at, MAP_WET_BULBS_C), ignore_index=True)
    table = pd.DataFrame({(case, control): n for (control, case), n in zip(tasks, numbers)}).T
    table.index.names = ["case", "control"]
    fixed = table.xs("optimizer_25c", level="control")["total_mwh"]
    table["total_less_than_optimizer_25c_mwh"] = fixed.reindex(table.index, level="case") - table["total_mwh"]
    table.round(4).to_csv(OUTPUT / "yearly_results.csv")
    print(table.round(3).T.to_string())
    best.round(4).to_csv(OUTPUT / "best_inlet_steady_state.csv", index=False)
    for case in CASES:
        by_weather, by_month = inlet_by_weather_and_month(case)
        by_weather.round(3).to_csv(OUTPUT / f"inlet_by_wet_bulb_{case}.csv")
        by_month.round(3).to_csv(OUTPUT / f"inlet_by_month_{case}.csv")
        print(case, by_weather.round(2).T.to_string(), by_month.round(2).T.to_string(), sep="\n")
    plot_pue_against_total(table)
    plot_best_inlet()


if __name__ == "__main__":
    main()
