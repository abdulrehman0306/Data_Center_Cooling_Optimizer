"""Stage 5 result: a chiller trip, with the plant controlled by the real PLC.

Run: python stage5_report.py          uses TwinCAT
     python stage5_report.py --copy   uses the Python copy of the rules
Writes the plot and the values to results/stage5.
"""

import sys
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

import settings
from control.closed_loop import ClosedLoop
from plc_link.plant_types import ChillerState
from stage2_report import AQUA, BLUE, INK, MUTED, ORANGE, style

OUTPUT = Path("results/stage5")
TRIP_AT_S = 60


def make_control():
    if "--copy" in sys.argv:
        from control.plc_rules import PlantControl
        return PlantControl(), "Python copy"
    from plc_link.plant_link import TwinCatControl
    return TwinCatControl(), "TwinCAT"


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    control, name = make_control()
    loop = ClosedLoop(control, it_load_kw=1000.0, wet_bulb_c=15.0)
    loop.run(60)
    loop.run(5400, step_s=5)        # wait until everything is calm

    rows = []
    start_s = loop.time_s

    def record(now):
        rows.append({
            "time_s": now.time_s - start_s,
            "chw_supply_c": now.plant.chw_supply_c,
            "server_inlet_c": now.plant.server_inlet_c,
            "chiller_cooling_kw": now.plant.chiller_cooling_kw,
            "chillers_running": len(now.chillers_running()),
            "standby_state": now.status.nChillerState[2],
        })

    loop.watchers.append(record)
    loop.run(TRIP_AT_S)
    loop.plant.chiller_fault[0] = True
    loop.run(840)
    if hasattr(control, "close"):
        control.close()

    table = pd.DataFrame(rows).set_index("time_s")
    table.round(3).to_csv(OUTPUT / "chiller_trip.csv")
    running = table[(table.index > TRIP_AT_S) & (table["standby_state"] == ChillerState.RUNNING)]
    print(f"Controlled by: {name}")
    print(f"Standby chiller running after {running.index[0] - TRIP_AT_S:.0f} s")
    print(f"Highest supply temperature {table['chw_supply_c'].max():.2f} C")
    print(f"Highest server inlet temperature {table['server_inlet_c'].max():.2f} C")

    fig, (top, bottom) = plt.subplots(2, 1, figsize=(9, 6.5), sharex=True)
    minutes = (table.index - TRIP_AT_S) / 60
    top.plot(minutes, table["chiller_cooling_kw"], color=BLUE, linewidth=2)
    style(top, "Chiller 1 trips at minute 0, chiller 3 takes over", "Chiller cooling in kW")
    top.set_ylim(0, None)
    bottom.plot(minutes, table["server_inlet_c"], color=ORANGE, linewidth=2, label="Server inlet air")
    bottom.plot(minutes, table["chw_supply_c"], color=AQUA, linewidth=2, label="Chilled water supply")
    bottom.axhline(settings.SERVER_INLET_LIMIT_C, color=MUTED, linewidth=1.2, linestyle="--")
    bottom.text(minutes[-1], settings.SERVER_INLET_LIMIT_C + 0.4, "Inlet limit 27 °C", ha="right", color=MUTED, fontsize=9)
    style(bottom, "", "Temperature in °C")
    bottom.set_ylim(0, 30)
    bottom.set_xlabel("Minutes after the trip", color=MUTED)
    bottom.legend(frameon=False, labelcolor=INK, loc="center right")
    fig.tight_layout()
    fig.savefig(OUTPUT / "chiller_trip.png", dpi=130, facecolor="white")


if __name__ == "__main__":
    main()
