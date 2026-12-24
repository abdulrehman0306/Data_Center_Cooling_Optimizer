"""The data that Python and the PLC exchange.

These structures have the same order and types as the ST_ types in the PLC
project. The Python copy of the PLC rules uses them too, so both can be compared
value by value. Lists have three entries, index 0 is unit 1. The states and trip
causes have the same names and values as the E_ types in the PLC project.
"""

import ctypes
from enum import IntEnum

Bool3 = ctypes.c_bool * 3
Int3 = ctypes.c_int16 * 3


class ChillerState(IntEnum):
    """State of a chiller (E_ChillerState)."""

    OFF = 0
    WAIT_FLOW = 1
    STARTING = 2
    RUNNING = 3
    STOPPING = 4
    TRIPPED = 5


class ChillerTripCause(IntEnum):
    """Why a chiller tripped (E_ChillerTripCause)."""

    NONE = 0
    CHILLER_FAULT = 1
    NO_RUN_FEEDBACK = 2
    CHW_FLOW_LOST = 3
    CW_FLOW_LOST = 4
    NO_FLOW_AT_START = 5
    CONDENSER_TOO_COLD = 6


class PumpTripCause(IntEnum):
    """Why a pump or the tower fan tripped (E_PumpTripCause)."""

    NONE = 0
    DRIVE_FAULT = 1
    NO_RUN_FEEDBACK = 2


class PlantInputs(ctypes.Structure):
    """Sensors and feedbacks, from the plant to the PLC (ST_PlantInputs)."""

    _fields_ = [
        ("fChwSupplyC", ctypes.c_double),
        ("fChwReturnC", ctypes.c_double),
        ("fTowerWaterC", ctypes.c_double),
        ("fServerInletC", ctypes.c_double),
        ("fCoolingLoadKw", ctypes.c_double),
        ("fTankColdPercent", ctypes.c_double),
        ("fCondenserInC", ctypes.c_double),
        ("bChillerHealthy", Bool3),
        ("bChillerFeedback", Bool3),
        ("bChwFlow", Bool3),
        ("bCwFlow", Bool3),
        ("bChwPumpHealthy", Bool3),
        ("bChwPumpFeedback", Bool3),
        ("bCwPumpHealthy", Bool3),
        ("bCwPumpFeedback", Bool3),
        ("bFanHealthy", ctypes.c_bool),
        ("bFanFeedback", ctypes.c_bool),
        ("bOnline", ctypes.c_bool),
    ]


class OptimizerSetpoints(ctypes.Structure):
    """Suggestions of the optimizer (ST_OptimizerSetpoints)."""

    _fields_ = [
        ("fChwSetpointC", ctypes.c_double),
        ("fTankFlowM3h", ctypes.c_double),
        ("fInletSetpointC", ctypes.c_double),
        ("nHeartbeat", ctypes.c_uint32),
        ("nChillers", ctypes.c_int16),
        ("bFreeCooling", ctypes.c_bool),
    ]


class OperatorCommands(ctypes.Structure):
    """Switches and buttons (ST_OperatorCommands)."""

    _fields_ = [
        ("bEnable", ctypes.c_bool),
        ("bRemote", ctypes.c_bool),
        ("bReset", ctypes.c_bool),
        ("bAcknowledge", ctypes.c_bool),
    ]


class PlantOutputs(ctypes.Structure):
    """Commands from the PLC to the plant (ST_PlantOutputs)."""

    _fields_ = [
        ("fChwSetpointC", ctypes.c_double),
        ("fTankFlowM3h", ctypes.c_double),
        ("fChwPumpSpeed", ctypes.c_double),
        ("fFanSpeed", ctypes.c_double),
        ("fMixingValve", ctypes.c_double),
        ("fInletSetpointC", ctypes.c_double),
        ("bChillerRun", Bool3),
        ("bChillerValve", Bool3),
        ("bChwPumpRun", Bool3),
        ("bCwPumpRun", Bool3),
        ("bFanRun", ctypes.c_bool),
        ("bFreeCoolingValve", ctypes.c_bool),
    ]


class PlantStatus(ctypes.Structure):
    """Status of the PLC (ST_PlantStatus)."""

    _fields_ = [
        ("fChillerRunHours", ctypes.c_double * 3),
        ("nMode", ctypes.c_int16),
        ("nChillersNeeded", ctypes.c_int16),
        ("nHelp", ctypes.c_int16),
        ("nChillerState", Int3),
        ("nChillerTrip", Int3),
        ("nChwPumpTrip", Int3),
        ("nCwPumpTrip", Int3),
        ("nFanTrip", ctypes.c_int16),
        ("nAlarmState", ctypes.c_int16 * 16),
        ("bLinkOk", ctypes.c_bool),
        ("bSetpointLimited", ctypes.c_bool),
        ("bFreeCoolingBlocked", ctypes.c_bool),
    ]


def as_dict(structure):
    """Structure as a normal dictionary, arrays as lists."""
    values = {}
    for name, _ in structure._fields_:
        value = getattr(structure, name)
        values[name] = list(value) if isinstance(value, ctypes.Array) else value
    return values
