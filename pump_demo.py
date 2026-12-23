"""Stage 1 demo: start, trip, reset and stop the pump in the PLC from Python."""

from plc_link.pump import TRIP_CAUSES, connect, read_status, wait_for, write_bool


def show(plc, text):
    status = read_status(plc)
    print(
        f"{text:32} command={status['bRunCommand']!s:5} running={status['bRunning']!s:5} "
        f"trip={TRIP_CAUSES[status['nTripCause']]:16} run hours={status['fRunHours']:.5f}"
    )


def main():
    plc = connect()
    try:
        show(plc, "At the beginning")

        write_bool(plc, "bStartCmd", True)
        wait_for(plc, "bRunning", True, timeout_s=3)
        show(plc, "After start")

        write_bool(plc, "bSimDriveFault", True)
        wait_for(plc, "bTripped", True, timeout_s=1)
        show(plc, "After a drive fault")

        write_bool(plc, "bSimDriveFault", False)
        write_bool(plc, "bResetCmd", True)
        wait_for(plc, "bTripped", False, timeout_s=1)
        show(plc, "After reset, still stopped")

        write_bool(plc, "bStartCmd", True)
        wait_for(plc, "bRunning", True, timeout_s=3)
        show(plc, "After a new start")
    finally:
        # Leave the pump stopped and healthy, also when a step above failed.
        write_bool(plc, "bSimDriveFault", False)
        write_bool(plc, "bStopCmd", True)
        plc.close()


if __name__ == "__main__":
    main()
