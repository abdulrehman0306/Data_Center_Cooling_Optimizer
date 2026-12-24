"""Stage 12 results: what the minimum condenser water temperature costs.

Run: python -m control.optimizer_run forecast_error server_fans_middle lowest_cooling_middle lowest_total_middle
                                     first, it calculates the optimizer years (long)
     python stage12_report.py        year tables and plot in results/stage12
     python stage12_report.py --plc  mixing valve on the PLC in TwinCAT, table and plot
"""

import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import settings
from control import plc_limits as limits
from control.closed_loop import ClosedLoop
from control.optimizer_run import RUNS_WITH_MINIMUM, RUNS_WITHOUT_MINIMUM, load_year
from control.simple_rule import run_simple_rule
from control.year_run import run_baseline, summary, year_inputs
from stage2_report import AQUA, BLUE, INK, MUTED, NO_COOLING, ORANGE, style

OUTPUT = Path("results/stage12")
MIDDLE = settings.SERVER_FAN_SENSITIVITY_PER_K["middle"]
CONTROLS = {
    "baseline_10c": "Baseline, 10 °C water",
    "simple_rule_12c": "Simple rule, 12 °C water",
    "server_fans_middle": "Optimizer, fixed 25 °C",
    "lowest_cooling_middle": "Optimizer for lowest PUE",
    "lowest_total_middle": "Optimizer for lowest total energy",
    "forecast_error": "Optimizer as in Stage 6, without server fans",
}


def save(fig, name):
    fig.tight_layout()
    fig.savefig(OUTPUT / name, dpi=130, facecolor="white")
    plt.close(fig)


def control_year(control, with_minimum):
    """The year of one control. Returns its rows and the length of a step in hours."""
    settings.CONDENSER_SETPOINT_C = limits.CONDENSER_SETPOINT_C if with_minimum else None
    if control == "baseline_10c":
        return run_baseline(year_inputs(), 10.0, fan_sensitivity=MIDDLE)[0], settings.TIME_STEP_H
    if control == "simple_rule_12c":
        return run_simple_rule(year_inputs(step_h=1.0), 12.0, MIDDLE), 1.0
    return load_year(control, RUNS_WITH_MINIMUM if with_minimum else RUNS_WITHOUT_MINIMUM), settings.TIME_STEP_H


def key_numbers(task):
    """Yearly numbers of one control, with or without the mixing valve."""
    year, step_h = control_year(*task)
    assert len(year) * step_h == 8760, f"{task} has not all time steps"
    numbers = summary(year, step_h)
    numbers = numbers[["cooling_mwh", "chiller_mwh", "server_fan_extra_mwh", "total_mwh", "yearly_pue",
                       "highest_server_inlet_c", "largest_missing_cooling_kw"]]
    # Only while the chillers have work. A chiller without load does not need lift.
    chiller = year[(year["chillers_on"] > 0) & (year["chiller_cooling_kw"] > 1.0)]
    numbers["free_cooling_heat_mwh"] = year["free_cooling_kw"].sum() * step_h / 1000
    numbers["hours_without_chiller"] = (year["chillers_on"] == 0).sum() * step_h
    numbers["hours_with_chiller"] = len(chiller) * step_h
    numbers["hours_chiller_water_below_minimum"] = (
        chiller["condenser_in_c"] < limits.CONDENSER_MIN_C).sum() * step_h
    numbers["lowest_condenser_water_c"] = chiller["condenser_in_c"].min()
    mixing = year["mixing_share"] if "mixing_share" in year else 0 * year["chillers_on"]
    numbers["hours_mixing_valve_open"] = (mixing > 0).sum() * step_h
    numbers["highest_mixing_share"] = mixing.max()
    return numbers


def plot_cost(cost):
    """Extra energy because of the minimum, for each control."""
    rows = cost.drop("forecast_error")
    fig, ax = plt.subplots(figsize=(9.5, 3.9))
    places = np.arange(len(rows))
    for shift, column, color, label in ((-0.19, "cooling_mwh", BLUE, "Cooling energy"),
                                        (0.19, "total_mwh", ORANGE, "Total energy of the site")):
        ax.barh(places + shift, rows[column], height=0.34, color=color, label=label)
        for y, value in zip(places + shift, rows[column]):
            ax.text(max(value, 0) + 0.3, y, f"{value:+.1f}" if abs(value) > 0.05 else "0", va="center",
                    color=INK, fontsize=9)
    ax.set_yticks(places, [CONTROLS[c] for c in rows.index])
    ax.invert_yaxis()
    ax.set_xlim(min(0, rows[["cooling_mwh", "total_mwh"]].min().min() - 2),
                rows[["cooling_mwh", "total_mwh"]].max().max() * 1.15)
    style(ax, "Extra energy in one year with condenser water at 18.3 °C or above, in MWh", "")
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", color="#e7e7e7", linewidth=0.8)
    ax.tick_params(axis="y", labelcolor=INK)
    ax.legend(frameon=False, ncols=2, loc="upper center", bbox_to_anchor=(0.4, -0.1), labelcolor=INK, fontsize=9)
    save(fig, "cost_of_the_minimum.png")


def year_report():
    tasks = [(control, with_minimum) for control in CONTROLS for with_minimum in (False, True)]
    with ProcessPoolExecutor(max_workers=3) as pool:
        numbers = list(pool.map(key_numbers, tasks))
    names = [(control, "with" if with_minimum else "without") for control, with_minimum in tasks]
    table = pd.DataFrame(dict(zip(names, numbers))).T
    table.index.names = ["control", "minimum"]
    table.round(4).to_csv(OUTPUT / "yearly_results.csv")
    print(table.round(3).T.to_string())
    without = table.xs("without", level="minimum")
    cost = table.xs("with", level="minimum") - without
    cost["cooling_percent"] = 100 * cost["cooling_mwh"] / without["cooling_mwh"]
    cost["total_percent"] = 100 * cost["total_mwh"] / without["total_mwh"]
    cost.round(4).to_csv(OUTPUT / "cost_of_the_minimum.csv")
    print(cost.round(3).T.to_string())
    plot_cost(cost)


def run_on_plc(stuck):
    """Change from two chillers to free cooling with one chiller at 7 C wet-bulb."""
    from plc_link.plant_link import TwinCatControl
    control = TwinCatControl()
    loop = ClosedLoop(control, it_load_kw=1000.0, wet_bulb_c=7.0)
    loop.operator.bRemote = True
    loop.optimizer.fChwSetpointC = 12.0
    loop.run(3600, step_s=5)
    loop.plant.mixing_valve_stuck = stuck
    loop.optimizer.nChillers = 1
    loop.optimizer.bFreeCooling = True
    start_s, rows = loop.time_s, []

    def record(now):
        rows.append({
            "time_s": now.time_s - start_s,
            "tower_side_c": now.plant.tower_side_c,
            "condenser_in_c": now.plant.condenser_in_c,
            "valve_percent": 100 * now.plant.mixing_share,
            "server_inlet_c": now.plant.server_inlet_c,
            "chw_supply_c": now.plant.chw_supply_c,
            "free_cooling_valve": now.outputs.bFreeCoolingValve,
            "alarm": now.status.nAlarmState[15],
            "chiller_trips": sum(cause == 6 for cause in now.status.nChillerTrip),
        })

    loop.watchers.append(record)
    try:
        loop.run(3600)
    finally:
        control.close()
    return pd.DataFrame(rows).set_index("time_s")


def plot_valve(runs):
    """Left: the valve works. Right: it is stuck, so free cooling is stopped."""
    fig, axes = plt.subplots(2, 2, figsize=(12, 6.4), sharex=True, sharey="row", height_ratios=[2, 1])
    for column, (title, run) in enumerate(runs.items()):
        top, bottom = axes[:, column]
        minutes = run.index / 60
        top.plot(minutes, run["tower_side_c"], color=AQUA, linewidth=2, label="Water before the mixing valve")
        top.plot(minutes, run["condenser_in_c"], color=BLUE, linewidth=2, label="Water to the condensers")
        top.axhline(limits.CONDENSER_MIN_C, color=INK, linewidth=1, linestyle="--")
        style(top, title, "°C" if column == 0 else "")
        for name, begins in (("Alarm, free cooling stops", run["alarm"] == 1), ("Trip", run["chiller_trips"] > 0)):
            if begins.any():
                at = begins.idxmax() / 60
                for ax in (top, bottom):
                    ax.axvline(at, color=NO_COOLING, linewidth=1)
                top.text(at + 1.5, 15.7, name, color=INK, fontsize=9)
        bottom.plot(minutes, run["valve_percent"], color=ORANGE, linewidth=2)
        bottom.set_ylim(-3, 100)
        style(bottom, "Mixing valve", "Percent open" if column == 0 else "")
        bottom.set_xlabel("Minutes after the change to free cooling with one chiller", color=MUTED)
    axes[0, 0].text(60, limits.CONDENSER_MIN_C + 0.08, "Minimum 18.3 °C", ha="right", va="bottom", color=INK, fontsize=9)
    fig.legend(*axes[0, 0].get_legend_handles_labels(), frameon=False, ncols=2, loc="lower center", labelcolor=INK)
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(OUTPUT / "mixing_valve.png", dpi=130, facecolor="white")
    plt.close(fig)


def plc_report():
    runs = {"Mixing valve works": run_on_plc(False), "Mixing valve is stuck": run_on_plc(True)}
    for name, run in zip(("works", "stuck"), runs.values()):
        run.round(3).to_csv(OUTPUT / f"mixing_valve_{name}.csv")
        below = run["condenser_in_c"] < limits.CONDENSER_MIN_C
        print(name, {
            "first_below_s": below.idxmax() if below.any() else None,
            "seconds_below": int(below.sum()),
            "alarm_s": (run["alarm"] == 1).idxmax() if (run["alarm"] == 1).any() else None,
            "trip_s": (run["chiller_trips"] > 0).idxmax() if (run["chiller_trips"] > 0).any() else None,
            "lowest_condenser_c": round(run["condenser_in_c"].min(), 2),
            "last_condenser_c": round(run["condenser_in_c"].iloc[-1], 2),
            "last_valve_percent": round(run["valve_percent"].iloc[-1], 1),
            "highest_inlet_c": round(run["server_inlet_c"].max(), 2),
            "chillers_tripped": int(run["chiller_trips"].max()),
            "last_free_cooling_valve": bool(run["free_cooling_valve"].iloc[-1]),
        })
    plot_valve(runs)


if __name__ == "__main__":
    OUTPUT.mkdir(parents=True, exist_ok=True)
    plc_report() if "--plc" in sys.argv else year_report()
