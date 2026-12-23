"""Limits and times of the plant control, same names and values as in the PLC.

The PLC list is twincat/CoolingPlant/CoolingPlc/GVLs/GVL_Limits.TcGVL. A test
checks that both lists are equal. Times are in seconds of process time.
"""

# Number of units. One more is installed than needed (N+1).
UNITS_INSTALLED = 3
UNITS_ON_DUTY = 2

# Limits for the setpoints from Python
CHW_SETPOINT_MIN_C = 8.0
CHW_SETPOINT_MAX_C = 16.0
TANK_FLOW_MAX_M3H = 60.0
TANK_EMPTY_PERCENT = 5.0
TANK_FULL_PERCENT = 95.0

# New setpoints are reached as a ramp, because the plant is slow
SETPOINT_RAMP_K_PER_MIN = 0.5
TANK_RAMP_M3H_PER_MIN = 6.0
# The setpoint does not fall further while the water is this much warmer
SETPOINT_HOLD_K = 1.0

# Used when the optimizer is not there
CHW_SETPOINT_SAFE_C = 10.0
HEARTBEAT_TIMEOUT_S = 60.0

# Staging of the chillers by load
CHILLER_RATED_KW = 815.8
STAGE_UP_SHARE = 0.90
STAGE_DOWN_SHARE = 0.80

# The PLC adds chillers by itself when the cooling is too weak
SUPPLY_TOO_WARM_K = 2.0
INLET_WARNING_C = 26.5
HELP_DELAY_S = 120.0
HELP_RELEASE_S = 1800.0

# Chiller sequence
MIN_RUN_S = 900.0
MIN_OFF_S = 600.0
FLOW_STABLE_S = 5.0
FLOW_START_TIMEOUT_S = 60.0
FLOW_LOST_S = 5.0
CHILLER_FEEDBACK_S = 30.0
CHILLER_AFTER_RUN_S = 30.0

# Pumps and fan
PUMP_FEEDBACK_S = 3.0
CW_PUMP_AFTER_RUN_S = 60.0

# Free cooling: the tower water must be colder than the return water
FREE_COOLING_OPEN_K = 1.0
# The chillers may stop when the tower water is this much below the setpoint
FREE_COOLING_READY_K = 0.5

# Control loops
INLET_SETPOINT_C = 25.0
TOWER_SETPOINT_C = 20.0
PUMP_SPEED_MIN = 30.0
# Speed for each open chiller valve, so that all chillers get enough water:
# 31.5 m3/h for a chiller, 200 m3/h for two pumps at full speed.
PUMP_SPEED_PER_VALVE = 16.0
FAN_SPEED_MIN = 20.0

# Alarms
INLET_ALARM_C = 27.0
ALARM_COUNT = 15
