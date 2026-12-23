"""Read and write the pump variables in the TwinCAT PLC over ADS."""

import os
import time

import pyads

from plc_link.plant_types import PumpTripCause

# ADS port of the first PLC program in a TwinCAT 3 runtime.
PLC_PORT = 851

TRIP_CAUSES = {
    PumpTripCause.NONE: "none",
    PumpTripCause.DRIVE_FAULT: "drive fault",
    PumpTripCause.NO_RUN_FEEDBACK: "no run feedback",
}

STATUS_TYPES = {
    "bRunCommand": pyads.PLCTYPE_BOOL,
    "bRunning": pyads.PLCTYPE_BOOL,
    "bTripped": pyads.PLCTYPE_BOOL,
    "nTripCause": pyads.PLCTYPE_INT,
    "fRunHours": pyads.PLCTYPE_LREAL,
}


def connect():
    """Open the connection to the PLC and return it.

    The AMS Net ID is different on every computer, so it comes from the
    environment variable TWINCAT_AMS_NET_ID.
    """
    ams_net_id = os.environ.get("TWINCAT_AMS_NET_ID")
    if not ams_net_id:
        raise RuntimeError("Set TWINCAT_AMS_NET_ID to the AMS Net ID of the TwinCAT runtime")
    plc = pyads.Connection(ams_net_id, PLC_PORT)
    plc.open()
    return plc


def write_bool(plc, name, value):
    """Write one BOOL of GVL_Pump, for example a command or a test switch."""
    plc.write_by_name("GVL_Pump." + name, value, pyads.PLCTYPE_BOOL)


def read_status(plc):
    """Return the pump status as a dictionary. fRunHours is in hours."""
    status = {}
    for name, plc_type in STATUS_TYPES.items():
        status[name] = plc.read_by_name("GVL_Pump." + name, plc_type)
    return status


def wait_for(plc, name, value, timeout_s):
    """Wait until a status value is reached. Return the time it took in seconds."""
    start = time.monotonic()
    while time.monotonic() - start < timeout_s:
        if read_status(plc)[name] == value:
            return time.monotonic() - start
        time.sleep(0.02)
    raise TimeoutError(f"{name} did not become {value} within {timeout_s} s")
