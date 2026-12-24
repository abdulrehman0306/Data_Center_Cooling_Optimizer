"""Stage 10 results: how much of the saving is left when the servers' own fans count?

The four controls of Stage 6 are calculated again with extra server power in warm
air (plant/servers.py). The controls themselves are unchanged and do not know
about it. The same cases without extra power are the results of Stage 6.

Run: python -m control.optimizer_run   first, it calculates the optimizer years (long)
     python stage10_report.py          tables and plots in results/stage10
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
from stage2_report import BLUE, INK, MUTED, NO_COOLING, ORANGE, style

OUTPUT = Path("results/stage10")
CASES = {"none": 0.0, **settings.SERVER_FAN_SENSITIVITY_PER_K}
CONTROLS = {
    "baseline_10c": "Baseline, fixed 10 °C",
    "baseline_12c": "Baseline, fixed 12 °C",
    "simple_rule_12c": "Simple rule with partial\nfree cooling, fixed 12 °C",
    "optimizer": "Optimizer for cooling energy,\nforecast with error",
}


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUTPUT / name, dpi=130, facecolor="white")
    plt.close(fig)


def control_year(control, case):
    """The year of one control. Returns its rows and the length of a step in hours."""
    if control == "optimizer":
        return load_year("forecast_error" if case == "none" else f"server_fans_{case}"), settings.TIME_STEP_H
    if control == "simple_rule_12c":
        # Hourly steps as in Stage 6.
        return run_simple_rule(year_inputs(step_h=1.0), 12.0, fan_sensitivity=CASES[case]), 1.0
    supply_c = 10.0 if control == "baseline_10c" else 12.0
    return run_baseline(year_inputs(), supply_c, fan_sensitivity=CASES[case])[0], settings.TIME_STEP_H


def key_numbers(task):
    """Numbers of one year, and the hours at each server inlet temperature."""
    control, case = task
    year, step_h = control_year(control, case)
    assert len(year) * step_h == 8760, f"{control} {case} has not all time steps"
    all_numbers = summary(year, step_h)
    inlet_c = year["server_inlet_c"]
    numbers = all_numbers[["cooling_mwh", "server_fan_extra_mwh", "it_mwh", "other_mwh", "total_mwh", "yearly_pue"]]
    numbers["server_fan_extra_percent_of_total"] = 100 * numbers["server_fan_extra_mwh"] / numbers["total_mwh"]
    numbers["hours_without_chiller"] = (year["chillers_on"] == 0).sum() * step_h
    numbers["mean_server_inlet_c"] = inlet_c.mean()
    numbers["highest_server_inlet_c"] = inlet_c.max()
    numbers["hours_inlet_above_25_1_c"] = (inlet_c > 25.1).sum() * step_h
    numbers["largest_missing_cooling_kw"] = all_numbers["largest_missing_cooling_kw"]
    # Hours in steps of 0.1 K, from 23.0 to 26.5 C.
    hours = np.histogram(inlet_c, bins=np.arange(22.95, 26.6, 0.1))[0] * step_h
    return numbers, hours


def add_savings(table):
    """What each control saves against the baseline with 10 C, in the same case."""
    base = table.xs("baseline_10c", level="control")
    for name in ("cooling", "total"):
        saved = base[f"{name}_mwh"].reindex(table.index, level="case") - table[f"{name}_mwh"]
        table[f"{name}_saved_mwh"] = saved
        table[f"{name}_saved_percent"] = 100 * saved / base[f"{name}_mwh"].reindex(table.index, level="case")
    # Compared with the cooling saving that was reported without server fans.
    before = table.xs("none", level="case")["cooling_saved_mwh"].reindex(table.index, level="control")
    table["part_of_cooling_saving_left_percent"] = (100 * table["total_saved_mwh"] / before).where(before > 0)
    return table


def plot_total_energy(table):
    """Total energy of the site for the middle case, from zero, in its parts."""
    rows = table.xs("middle", level="case")
    parts = [
        ("Servers at 24 °C", rows["it_mwh"] - rows["server_fan_extra_mwh"], NO_COOLING),
        ("Extra server power in warm air", rows["server_fan_extra_mwh"], ORANGE),
        ("UPS, transformers, lighting", rows["other_mwh"], "#8c8c8c"),
        ("Cooling", rows["cooling_mwh"], BLUE),
    ]
    fig, ax = plt.subplots(figsize=(10, 4.4))
    left = np.zeros(len(rows))
    for label, values, color in parts:
        # The extra server power is so thin that a white edge would hide it.
        thin = color == ORANGE
        ax.barh(range(len(rows)), values, left=left, height=0.58, color=color, label=label,
                edgecolor="white", linewidth=0 if thin else 1.0, zorder=3 if thin else 2)
        left += values.to_numpy()
    for y, (_, row) in enumerate(rows.iterrows()):
        label = f"{row['total_mwh']:.0f}, PUE {row['yearly_pue']:.3f}\nextra server power {row['server_fan_extra_mwh']:.0f}"
        ax.text(row["total_mwh"] + 80, y, label, va="center", color=INK, fontsize=9)
    ax.set_yticks(range(len(rows)), [CONTROLS[c] for c in rows.index])
    ax.invert_yaxis()
    ax.set_xlim(0, 14200)
    style(ax, "Total energy of the site in one year in MWh, middle case (0.425 % per °C)", "")
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color="#e7e7e7", linewidth=0.8)
    ax.tick_params(axis="y", labelcolor=INK)
    ax.legend(frameon=False, ncols=4, loc="upper center", bbox_to_anchor=(0.4, -0.08), labelcolor=INK, fontsize=9)
    save(fig, "total_energy.png")


def plot_inlet_temperature(hours):
    """How many hours each control spends at each server inlet temperature."""
    centers = np.arange(23.0, 26.55, 0.1)[:len(hours[("baseline_10c", "middle")])]
    fig, axes = plt.subplots(2, 1, figsize=(10, 5.6), sharex=True, sharey=True)
    for ax, control, title in (
        (axes[0], "baseline_10c", "Baseline, fixed 10 °C"), (axes[1], "optimizer", "Optimizer for cooling energy")):
        ax.bar(centers, hours[(control, "middle")], width=0.085, color=BLUE)
        ax.axvline(settings.SERVER_FAN_THRESHOLD_C, color=ORANGE, linewidth=1.6)
        style(ax, title, "Hours in the year")
    axes[0].text(settings.SERVER_FAN_THRESHOLD_C + 0.03, axes[0].get_ylim()[1] * 0.85,
                 "extra server power starts here", color=INK, fontsize=9)
    axes[1].set_xlabel("Server inlet temperature in °C, middle case", color=MUTED)
    save(fig, "server_inlet_hours.png")


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    tasks = [(control, case) for case in CASES for control in CONTROLS]
    with ProcessPoolExecutor(max_workers=3) as pool:
        results = dict(zip(tasks, pool.map(key_numbers, tasks)))
    table = pd.DataFrame({(case, control): results[(control, case)][0] for control, case in tasks}).T
    table.index.names = ["case", "control"]
    table = add_savings(table)
    table.round(4).to_csv(OUTPUT / "total_energy.csv")
    print(table.round(3).T.to_string())
    plot_total_energy(table)
    plot_inlet_temperature({task: hours for task, (_, hours) in results.items()})


if __name__ == "__main__":
    main()
