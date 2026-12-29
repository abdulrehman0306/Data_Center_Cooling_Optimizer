"""Stage 14 results: the tables and plots of the README, all for the plant with the mixing valve.

It uses the stored years of Stage 13, nothing is calculated again.

Run: python stage13_report.py          first, it makes the yearly numbers
     python stage14_report.py          tables and plots in results/stage14
"""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import settings
from stage2_report import BLUE, INK, MUTED, ORANGE, style
from stage13_report import OUTPUT as STAGE_13
from stage13_report import YEARS, control_year

OUTPUT = Path("results/stage14")
CASES = settings.SERVER_FAN_SENSITIVITY_PER_K
GOALS = {"lowest_cooling": ("Optimizer for lowest PUE", BLUE),
         "lowest_total": ("Optimizer for lowest total energy", ORANGE)}
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def save(fig, name):
    fig.savefig(OUTPUT / name, dpi=130, facecolor="white")
    plt.close(fig)


def real_saving(table):
    """How much of the cooling saving is left when the whole site is counted?"""
    rows = []
    for (control, case, year), row in table.iterrows():
        if case == "none" or control.startswith("baseline"):
            continue
        base = table.loc[("baseline_10c", case, year)]
        cooling, total = base["cooling_mwh"] - row["cooling_mwh"], base["total_mwh"] - row["total_mwh"]
        rows.append({"control": control, "case": case, "weather_year": year,
                     "cooling_saved_mwh": cooling,
                     "more_server_fan_mwh": row["server_fan_extra_mwh"] - base["server_fan_extra_mwh"],
                     "total_saved_mwh": total, "part_left_percent": 100 * total / cooling})
    return pd.DataFrame(rows).set_index(["control", "case", "weather_year"])


def goals_compared(table):
    """What the goal total energy changes against the goal lowest PUE."""
    columns = ["cooling_mwh", "server_fan_extra_mwh", "other_mwh", "total_mwh", "yearly_pue"]
    pue_goal = table[columns].xs("lowest_cooling", level="control")
    change = table[columns].xs("lowest_total", level="control") - pue_goal
    change["total_percent"] = 100 * change["total_mwh"] / pue_goal["total_mwh"]
    return change


def inlets():
    """Mean server inlet that each goal chooses, by outdoor temperature and by month."""
    parts = {}
    for year in YEARS:
        for goal in GOALS:
            for case in CASES:
                rows, _ = control_year(goal, case, year)
                inlet_c = rows["server_inlet_c"]
                parts[("wet_bulb", year, goal, case)] = inlet_c.groupby(rows["wet_bulb_c"].round()).mean()
                parts[("month", year, goal, case)] = inlet_c.groupby(rows.index.month).mean()
    return {kind: pd.DataFrame({key[1:]: part for key, part in parts.items() if key[0] == kind})
            for kind in ("wet_bulb", "month")}


def plot_goals(table, change):
    """Left: PUE and total energy of each control. Right: what the second goal changes."""
    fig, (left, right) = plt.subplots(1, 2, figsize=(12.5, 5), width_ratios=[1.15, 1])
    # Offset of the label in points and its side, so that no label covers another.
    labels = {
        "simple_rule_24c": ("Simple rule, 24 °C", -9, 0, "right"),
        "simple_rule_25c": ("Simple rule, 25 °C", 9, -9, "left"),
        "simple_rule_26c": ("Simple rule, 26 °C", 9, 0, "left"),
        "server_fans": ("Optimizer, fixed 25 °C", 9, -9, "left"),
        "lowest_cooling": ("Optimizer for lowest PUE", 9, 9, "left"),
        "lowest_total": ("Optimizer for lowest total energy", 9, -9, "left")}
    for control, (label, x, y, side) in labels.items():
        row = table.loc[(control, "middle", 2025)]
        color = GOALS[control][1] if control in GOALS else "#8c8c8c"
        left.scatter(row["yearly_pue"], row["total_mwh"], s=80, color=color, edgecolor="white", linewidth=1.5, zorder=3)
        left.annotate(label, (row["yearly_pue"], row["total_mwh"]), (x, y), textcoords="offset points",
                      ha=side, va="center", color=INK, fontsize=9)
    style(left, "PUE and total energy in 2025, 0.425 % per °C", "Total energy in MWh")
    left.set_xlabel("Yearly PUE (lower left is better)", color=MUTED)
    left.set_xlim(1.2155, 1.2515)
    left.set_ylim(10575, 10800)

    parts = [("Cooling", "cooling_mwh", BLUE), ("Extra server power", "server_fan_extra_mwh", ORANGE),
             ("Total energy", "total_mwh", INK)]
    for i, (label, column, color) in enumerate(parts):
        places = np.arange(len(CASES)) + (i - 1) * 0.26
        values = [change.loc[(case, 2025), column] for case in CASES]
        right.bar(places, values, width=0.23, color=color, label=label)
        for x, value in zip(places, values):
            right.text(x, value + (0.4 if value > 0 else -0.4), f"{value:+.1f}", ha="center",
                       va="bottom" if value > 0 else "top", color=INK, fontsize=9)
    right.axhline(0, color=MUTED, linewidth=0.8)
    style(right, "Goal total energy instead of lowest PUE, 2025", "Change in MWh per year")
    right.set_xticks(range(len(CASES)), [f"{name}, {100 * k:g} % per °C" for name, k in CASES.items()])
    right.set_ylim(-24, 13)
    right.legend(frameon=False, ncols=3, loc="lower center", labelcolor=INK, fontsize=9)
    fig.tight_layout()
    save(fig, "lowest_pue_or_lowest_total.png")


def plot_inlets(tables):
    """The band is the range between the low and the high case of the extra server power."""
    fig, axes = plt.subplots(1, 2, figsize=(12.5, 4.8), sharey=True)
    for ax, table in zip(axes, tables.values()):
        for goal, (label, color) in GOALS.items():
            for year, line in ((2025, "-"), (2024, "--")):
                values = table[year][goal].dropna()
                if year == 2025:
                    ax.fill_between(values.index, values["low"], values["high"], color=color, alpha=0.2, linewidth=0)
                ax.plot(values.index, values["middle"], line, color=color, linewidth=2, label=f"{label}, {year}")
        ax.set_ylim(23.8, 26.2)
    style(axes[0], "By outdoor temperature", "Mean server inlet in °C")
    axes[0].set_xlabel("Wet-bulb temperature in °C", color=MUTED)
    style(axes[1], "By month", "")
    axes[1].set_xticks(range(1, 13), MONTHS)
    fig.legend(*axes[0].get_legend_handles_labels(), frameon=False, ncols=2, loc="lower center", labelcolor=INK)
    fig.tight_layout(rect=(0, 0.11, 1, 1))
    save(fig, "best_server_inlet.png")


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    table = pd.read_csv(STAGE_13 / "yearly_results.csv").set_index(["control", "case", "weather_year"])
    left, change = real_saving(table), goals_compared(table)
    left.round(4).to_csv(OUTPUT / "real_saving.csv")
    change.round(4).to_csv(OUTPUT / "goals_compared.csv")
    print(left.round(2).to_string(), change.round(3).to_string(), sep="\n")
    tables = inlets()
    for kind, inlet_table in tables.items():
        inlet_table.round(3).to_csv(OUTPUT / f"inlet_by_{kind}.csv")
        print(inlet_table.xs("middle", axis=1, level=2).round(2).to_string())
    plot_goals(table, change)
    plot_inlets(tables)


if __name__ == "__main__":
    main()
