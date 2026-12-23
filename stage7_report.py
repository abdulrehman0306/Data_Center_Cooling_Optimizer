"""Stage 7 results: table and plots of the scenarios.

Run: python -m live.scenarios all      first, on TwinCAT (--copy for the copy)
     python stage7_report.py [--copy]  writes to results/stage7
"""

import sys

import matplotlib.pyplot as plt
import pandas as pd

import settings
from live.scenarios import OUTPUT, SCENARIOS
from stage2_report import AQUA, BLUE, INK, MUTED, ORANGE, style


def plot_scenario(name, folder):
    """Temperatures, cooling and tank of one scenario."""
    scenario = SCENARIOS[name]
    values = pd.read_csv(folder / f"{name}_values.csv")
    in_hours = scenario.hours > 6
    x = values["time_s"] / (3600 if in_hours else 60)
    fig, (top, middle, bottom) = plt.subplots(3, 1, figsize=(9, 8.4), sharex=True)

    top.plot(x, values["server_inlet_c"], color=ORANGE, linewidth=1.8, label="Server inlet air")
    top.plot(x, values["chw_supply_c"], color=BLUE, linewidth=1.8, label="Chilled water supply")
    top.plot(x, values["wet_bulb_c"], color=MUTED, linewidth=1.2, label="Wet-bulb outside")
    top.axhline(settings.SERVER_INLET_LIMIT_C, color=INK, linewidth=1, linestyle="--")
    top.text(x.iloc[-1], settings.SERVER_INLET_LIMIT_C + 0.5, "Inlet limit 27 °C", ha="right", color=INK, fontsize=9)
    top.set_ylim(min(0, values["wet_bulb_c"].min() - 1), 31)
    style(top, "Temperatures", "°C")
    top.legend(frameon=False, ncols=3, loc="lower right", bbox_to_anchor=(1, 1), labelcolor=INK, fontsize=9)

    middle.stackplot(x, values["free_cooling_kw"].clip(lower=0), values["chiller_cooling_kw"], colors=[AQUA, BLUE],
                     labels=["Free cooling", "Chillers"], linewidth=0)
    style(middle, "Cooling by", "kW")
    middle.legend(frameon=False, ncols=2, loc="lower right", bbox_to_anchor=(1, 1), labelcolor=INK, fontsize=9)

    bottom.plot(x, values["tank_cold_m3"], color=ORANGE, linewidth=1.8)
    bottom.set_ylim(0, settings.TANK_VOLUME_M3)
    style(bottom, "Cold water in the tank", "m³")
    bottom.set_xlabel("Hours" if in_hours else "Minutes", color=MUTED)

    for seconds, _, _ in scenario.actions:
        for ax in (top, middle, bottom):
            ax.axvline(seconds / 60, color=INK, linewidth=1, linestyle=":")
    control = "PLC program in TwinCAT" if folder.name == "twincat" else "Python copy of the PLC"
    fig.suptitle(f"{scenario.title} ({control})", x=0.02, ha="left", color=INK, fontsize=13)
    fig.tight_layout()
    fig.savefig(OUTPUT / f"{name}.png", dpi=120, facecolor="white")
    plt.close(fig)


def main():
    folder = OUTPUT / ("copy" if "--copy" in sys.argv else "twincat")
    rows = []
    for name in SCENARIOS:
        rows.append(pd.read_csv(folder / f"{name}_summary.csv", header=None, index_col=0)[1])
        plot_scenario(name, folder)
    table = pd.DataFrame(rows).set_index("scenario")
    table.to_csv(OUTPUT / f"scenarios_{folder.name}.csv")
    print(table.T.to_string())


if __name__ == "__main__":
    main()
