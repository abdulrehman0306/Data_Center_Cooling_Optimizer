"""Stage 4 results: the baseline control over the full weather year.

Run: python stage4_report.py   Writes tables and plots to results/stage4.
"""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import settings
from control.year_run import POWER_COLUMNS, run_baseline, summary, year_inputs
from stage2_report import AQUA, BLUE, INK, MUTED, NO_COOLING, ORANGE, style

OUTPUT = Path("results/stage4")
OTHER_SUPPLY_TEMPS_C = [8.0, 10.0, 12.0, 14.0]


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUTPUT / name, dpi=130, facecolor="white")
    plt.close(fig)


def monthly_table(year):
    """Energy in MWh, PUE and free cooling hours for each month (UTC)."""
    step_h = settings.TIME_STEP_H
    month = year.index.month
    energy = year[POWER_COLUMNS + ["cooling_power_kw", "it_load_kw"]].groupby(month).sum() * step_h / 1000
    energy.columns = [name.replace("_power_kw", "_mwh").replace("_load_kw", "_mwh") for name in energy.columns]
    energy["free_cooling_hours"] = year["free_cooling_on"].groupby(month).sum() * step_h
    other_share = settings.UPS_LOSS_SHARE + settings.OTHER_LOSS_SHARE + settings.LIGHTING_SHARE
    energy["pue"] = 1 + other_share + energy["cooling_mwh"] / energy["it_mwh"]
    energy.index.name = "month"
    return energy


def plot_months(months):
    """Stacked bars with the cooling energy of each month."""
    fig, ax = plt.subplots(figsize=(10, 5))
    names = [pd.Timestamp(2025, m, 1).strftime("%b") for m in months.index]
    pumps = months["chw_pump_mwh"] + months["cw_pump_mwh"]
    parts = [
        ("Chillers", months["chiller_mwh"], BLUE),
        ("Hall fans", months["hall_fan_mwh"], NO_COOLING),
        ("Water pumps", pumps, ORANGE),
        ("Tower fan", months["tower_fan_mwh"], AQUA),
    ]
    bottom = np.zeros(len(months))
    for label, values, color in parts:
        ax.bar(names, values, bottom=bottom, width=0.62, color=color, label=label, edgecolor="white", linewidth=1.5)
        bottom += values.to_numpy()
    for x, total in enumerate(bottom):
        ax.text(x, total + 2, f"{total:.0f}", ha="center", color=INK, fontsize=9)
    style(ax, "Baseline: cooling energy per month", "Electric energy in MWh")
    ax.legend(frameon=False, ncols=4, loc="upper center", bbox_to_anchor=(0.5, -0.07), labelcolor=INK)
    save(fig, "cooling_energy_per_month.png")


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    year, limits_c = run_baseline(year_inputs())
    numbers = summary(year)
    numbers["free_cooling_start_c"], numbers["free_cooling_stop_c"] = limits_c
    numbers["share_of_time_with_2_chillers"] = (year["chillers_on"] == 2).mean()
    numbers.round(4).to_csv(OUTPUT / "baseline_year.csv", index_label="name", header=["value"])
    print("Baseline year, 15 minute steps")
    print(numbers.round(3).to_string())

    months = monthly_table(year)
    months.round(3).to_csv(OUTPUT / "baseline_months.csv")
    print("\n" + months.round(2).to_string())
    plot_months(months)

    # How much the result depends on the chosen supply temperature. Hourly steps
    # are enough for this, the first line shows the difference to 15 minutes.
    hourly = year_inputs(step_h=1.0)
    rows = {}
    for supply_c in OTHER_SUPPLY_TEMPS_C:
        other_year, other_limits_c = run_baseline(hourly, supply_c, step_h=1.0)
        rows[supply_c] = summary(other_year, step_h=1.0)
        rows[supply_c]["free_cooling_start_c"] = other_limits_c[0]
    columns = ["cooling_mwh", "yearly_pue", "free_cooling_hours", "free_cooling_start_c",
               "highest_server_inlet_c", "largest_missing_cooling_kw"]
    table = pd.DataFrame(rows).T[columns]
    table.round(4).to_csv(OUTPUT / "other_supply_temperatures.csv", index_label="chw_supply_temp_c")
    print("\nOther fixed supply temperatures, hourly steps")
    print(table.round(3).to_string())


if __name__ == "__main__":
    main()
