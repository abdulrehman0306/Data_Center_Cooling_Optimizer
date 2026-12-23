"""Stage 2 results: weather year, free cooling hours and IT load.

Run: python stage2_report.py   Writes tables and plots to results/stage2.
"""

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

import settings
from inputs.free_cooling import free_cooling_mode
from inputs.it_load import it_load_kw
from inputs.weather import load_weather

OUTPUT = Path("results/stage2")
SUPPLY_TEMPS_C = [8, 12, 16, 20]
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, MUTED, GRID, NO_COOLING = "#191919", "#666666", "#e7e7e7", "#c2c2c2"


def style(ax, title, y_label):
    ax.set_title(title, loc="left", color=INK, fontsize=12)
    ax.set_ylabel(y_label, color=MUTED)
    ax.tick_params(colors=MUTED, length=0)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.spines["bottom"].set_color(NO_COOLING)


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUTPUT / name, dpi=130, facecolor="white")
    plt.close(fig)


def plot_weather(weather):
    daily = weather[["temp_c", "wet_bulb_c"]].resample("D").mean()
    fig, ax = plt.subplots(figsize=(10, 4.5))
    ax.plot(daily.index, daily["temp_c"], color=ORANGE, linewidth=1.6, label="Air temperature")
    ax.plot(daily.index, daily["wet_bulb_c"], color=BLUE, linewidth=1.6, label="Wet-bulb temperature")
    style(ax, f"Frankfurt/Main {settings.WEATHER_YEAR}, daily means", "Temperature in °C")
    ax.xaxis.set_major_locator(matplotlib.dates.MonthLocator())
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%b"))
    ax.legend(frameon=False, loc="upper left", labelcolor=INK)
    fig.text(0.99, 0.01, "Data: Deutscher Wetterdienst, CC BY 4.0, gaps filled", ha="right", fontsize=7, color=MUTED)
    save(fig, "weather_year.png")


def count_free_cooling(weather):
    rows = {}
    for supply_c in SUPPLY_TEMPS_C:
        modes = pd.Series(free_cooling_mode(weather["wet_bulb_c"], supply_c))
        rows[supply_c] = modes.value_counts()
    table = pd.DataFrame(rows).T.reindex(columns=["full", "partial", "none"]).fillna(0).astype(int)
    table.index.name = "chw_supply_temp_c"
    return table


def plot_free_cooling(table):
    fig, ax = plt.subplots(figsize=(8, 4.8))
    labels = [f"{t} °C" for t in table.index]
    bottom = pd.Series(0, index=table.index)
    looks = [
        ("full", "Full free cooling", AQUA, "white"),
        ("partial", "Partial", BLUE, "white"),
        ("none", "None, chillers only", NO_COOLING, INK),
    ]
    for column, label, color, text_color in looks:
        ax.bar(labels, table[column], bottom=bottom, width=0.55, color=color, label=label, edgecolor="white", linewidth=1.5)
        for x, t in enumerate(table.index):
            if table.loc[t, column] > 350:
                y = bottom[t] + table.loc[t, column] / 2
                ax.text(x, y, f"{table.loc[t, column]:,}", ha="center", va="center", color=text_color, fontsize=9)
        bottom = bottom + table[column]
    style(ax, "Hours per year by chilled water supply temperature", "Hours")
    ax.set_xlabel("Chilled water supply temperature", color=MUTED)
    ax.set_ylim(0, 8760)
    ax.legend(frameon=False, ncols=3, loc="upper center", bbox_to_anchor=(0.5, -0.15), labelcolor=INK)
    note = (
        f"Assumed: {settings.TOWER_APPROACH_K:.0f} K tower approach, "
        f"{settings.HEAT_EXCHANGER_APPROACH_K:.0f} K heat exchanger approach, "
        f"return water {settings.CHW_DELTA_T_K:.0f} K warmer. Weather: DWD {settings.WEATHER_YEAR}"
    )
    fig.text(0.99, 0.01, note, ha="right", fontsize=7, color=MUTED)
    save(fig, "free_cooling_hours.png")


def plot_it_load(load):
    # One summer week from Monday to Sunday, in local time.
    week = load.tz_convert("Europe/Berlin").loc["2025-06-02":"2025-06-08"]
    fig, ax = plt.subplots(figsize=(10, 3.8))
    ax.plot(week.index, week, color=BLUE, linewidth=2)
    style(ax, "ASSUMED IT load, one week (Monday to Sunday)", "IT load in kW")
    ax.set_ylim(0, 1100)
    ax.xaxis.set_major_locator(matplotlib.dates.DayLocator(tz=week.index.tz))
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%a", tz=week.index.tz))
    save(fig, "it_load_week.png")


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    weather = load_weather()
    plot_weather(weather)

    table = count_free_cooling(weather)
    table.to_csv(OUTPUT / "free_cooling_hours.csv")
    plot_free_cooling(table)
    print("Hours per year for each chilled water supply temperature")
    print(table.to_string())

    load = pd.Series(it_load_kw(weather.index), index=weather.index)
    plot_it_load(load)
    print(f"\nAssumed IT load: {load.min():.0f} to {load.max():.0f} kW, mean {load.mean():.0f} kW")


if __name__ == "__main__":
    main()
