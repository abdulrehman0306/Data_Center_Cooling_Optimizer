"""Stage 3 results: curves of the plant model and a check over the weather year.

Run: python stage3_report.py   Writes tables and plots to results/stage3.
"""

from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import settings
from inputs.free_cooling import free_cooling_mode
from inputs.it_load import it_load_kw
from inputs.weather import load_weather
from plant.chiller import CONDENSER_TEMP_MAX_C, chiller_capacity_kw, chiller_power_kw
from plant.plant import plant_step
from stage2_report import AQUA, BLUE, INK, MUTED, NO_COOLING, ORANGE, style

OUTPUT = Path("results/stage3")
CHECK_SUPPLY_C = 12.0


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUTPUT / name, dpi=130, facecolor="white")
    plt.close(fig)


def plot_chiller():
    """COP over part load for three condenser water temperatures."""
    fig, ax = plt.subplots(figsize=(8, 4.5))
    loads = np.linspace(0.1, 1.0, 60)
    for condenser_c, color in [(16, AQUA), (21, BLUE), (26, ORANGE)]:
        capacity = chiller_capacity_kw(10, condenser_c)
        cop = [r * capacity / chiller_power_kw(r * capacity, 10, condenser_c) for r in loads]
        ax.plot(loads * 100, cop, color=color, linewidth=2, label=f"{condenser_c} °C condenser water")
    style(ax, "Chiller efficiency, chilled water 10 °C", "COP (kW cooling per kW electric)")
    ax.set_xlabel("Part load in % of the capacity at these temperatures", color=MUTED)
    ax.set_ylim(0, None)
    ax.legend(frameon=False, labelcolor=INK, loc="lower right")
    save(fig, "chiller_cop.png")


def plot_tower():
    """Coldest tower water over the wet-bulb temperature, fan at full speed."""
    wet_bulbs = np.arange(-8, 24.1, 1.0)
    approach = []
    for wet_bulb_c in wet_bulbs:
        # The setpoint is far too low on purpose, so the fan runs at full speed.
        r = plant_step(1000, wet_bulb_c, 12.0, 2, False, tower_setpoint_c=-20.0)
        approach.append(r["tower_water_c"] - wet_bulb_c)
    fig, ax = plt.subplots(figsize=(8, 4.2))
    ax.plot(wet_bulbs, approach, color=BLUE, linewidth=2, label="Plant model")
    ax.axhline(settings.TOWER_APPROACH_K, color=NO_COOLING, linewidth=2, label="Fixed value used in Stage 2")
    style(ax, "Tower approach at 1000 kW IT load, fan at full speed", "Approach in K")
    ax.set_xlabel("Wet-bulb temperature in °C", color=MUTED)
    ax.set_ylim(0, None)
    ax.legend(frameon=False, labelcolor=INK, loc="lower left")
    save(fig, "tower_approach.png")
    return pd.Series(approach, index=wet_bulbs)


def plot_supply_temperature():
    """Cooling power and server inlet temperature over the supply temperature."""
    temps = np.arange(7, 18.1, 0.5)
    rows = [plant_step(1000, 8.0, t, 2, True) for t in temps]
    table = pd.DataFrame(rows, index=temps)
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(8, 7), sharex=True)
    parts = [
        ("chiller_power_kw", "Chillers", BLUE),
        ("chw_pump_power_kw", "Chilled water pumps", ORANGE),
        ("tower_fan_power_kw", "Tower fan", AQUA),
    ]
    for column, label, color in parts:
        top.plot(temps, table[column], color=color, linewidth=2, label=label)
    style(top, "1000 kW IT load, wet-bulb 8 °C, free cooling on, 2 chillers available", "Electric power in kW")
    top.legend(frameon=False, labelcolor=INK)
    bottom.plot(temps, table["server_inlet_c"], color=BLUE, linewidth=2)
    bottom.axhline(settings.SERVER_INLET_LIMIT_C, color=MUTED, linewidth=1.2, linestyle="--")
    bottom.text(7, settings.SERVER_INLET_LIMIT_C + 0.12, "ASHRAE recommended limit 27 °C", color=MUTED, fontsize=9)
    style(bottom, "Server inlet temperature", "Temperature in °C")
    bottom.set_xlabel("Chilled water supply temperature in °C", color=MUTED)
    save(fig, "supply_temperature.png")
    return table


def check_year(weather):
    """Run every hour with fixed settings and check that the heat adds up.

    This is a check of the model, not the baseline control. That is Stage 4.
    """
    load = it_load_kw(weather.index)
    rows = [
        plant_step(it, wet_bulb, CHECK_SUPPLY_C, 2, True)
        for it, wet_bulb in zip(load, weather["wet_bulb_c"])
    ]
    year = pd.DataFrame(rows, index=weather.index)
    heat_in = load + settings.HALL_FAN_POWER_KW + year["chiller_power_kw"]
    error = (year["rejected_kw"] - heat_in).abs()
    no_chiller = year["chiller_cooling_kw"] < 0.5
    stage2_full = free_cooling_mode(weather["wet_bulb_c"], CHECK_SUPPLY_C) == "full"
    checks = {
        "hours": len(year),
        "largest_heat_balance_error_kw": round(error.max(), 4),
        "heat_into_plant_mwh": round(heat_in.sum() / 1000, 1),
        "heat_out_of_tower_mwh": round(year["rejected_kw"].sum() / 1000, 1),
        "largest_missing_cooling_kw": round(year["missing_cooling_kw"].max(), 4),
        "highest_server_inlet_c": round(year["server_inlet_c"].max(), 2),
        "highest_condenser_water_c": round(year["condenser_in_c"].max(), 2),
        "hours_condenser_above_curve_range": int(((year["condenser_in_c"] > CONDENSER_TEMP_MAX_C) & ~no_chiller).sum()),
        "hours_without_chiller_plant_model": int(no_chiller.sum()),
        "hours_without_chiller_stage2_estimate": int(np.sum(stage2_full)),
    }
    return pd.Series(checks, name="value", dtype=object)


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    plot_chiller()
    approach = plot_tower()
    print("Tower approach in K at wet-bulb -8, 0, 8, 16, 24 C:")
    print(approach.loc[[-8, 0, 8, 16, 24]].round(1).to_string())

    table = plot_supply_temperature()
    columns = ["free_cooling_kw", "chiller_power_kw", "chw_pump_power_kw", "server_inlet_c", "cooling_power_kw", "pue"]
    print("\nSupply temperature sweep, wet-bulb 8 C")
    print(table[columns].loc[[8, 10, 12, 14, 16, 18]].round(3).to_string())
    table[columns].round(3).to_csv(OUTPUT / "supply_temperature.csv", index_label="chw_supply_temp_c")

    checks = check_year(load_weather())
    checks.to_csv(OUTPUT / "year_check.csv", index_label="check")
    print(f"\nWhole year at {CHECK_SUPPLY_C:.0f} C supply")
    print(checks.to_string())


if __name__ == "__main__":
    main()
