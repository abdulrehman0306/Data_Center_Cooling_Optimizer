"""Settings and assumptions of the project. Temperatures in C, power in kW."""

WEATHER_YEAR = 2025
WEATHER_FILE = "data/weather_frankfurt_2025.csv"

# ASSUMPTION: there is no public measured load of a whole data center hall.
IT_LOAD_NOMINAL_KW = 1000.0
IT_LOAD_DAILY_SWING = 0.05      # +5 % in the afternoon, -5 % at night
IT_LOAD_PEAK_HOUR = 15          # local time
IT_LOAD_WEEKEND_FACTOR = 0.95   # 5 % less on Saturday and Sunday

# ASSUMPTION: temperature steps of the free cooling path, typical design values.
# The cooling tower cannot cool its water down to the wet-bulb temperature.
TOWER_APPROACH_K = 4.0
# The heat exchanger between tower water and chilled water needs a difference too.
HEAT_EXCHANGER_APPROACH_K = 2.0
# Chilled water comes back this much warmer than it was supplied.
CHW_DELTA_T_K = 6.0

# ---------------------------------------------------------------------------
# Plant sizes. ASSUMPTION: chosen for a 1 MW hall, not taken from a real site.
# ---------------------------------------------------------------------------

WATER_HEAT_CAPACITY_KJ_PER_KG_K = 4.186
WATER_DENSITY_KG_PER_M3 = 1000.0

# Two chillers can carry the full load, the third is the standby (N+1).
CHILLERS_INSTALLED = 3
CHILLERS_ON_DUTY = 2
# Too little water in the evaporator can freeze or trip the chiller. ASSUMPTION:
# at least half of the flow in the chiller data set (0.01748 m3/s = 62.9 m3/h).
CHILLER_MIN_FLOW_M3_PER_H = 31.5

# Server hall
SERVER_INLET_LIMIT_C = 27.0       # ASHRAE recommended upper limit
SERVER_INLET_SETPOINT_C = 25.0    # 2 K below the limit
HALL_AIR_KW_PER_K = 110.0         # heat carried by the hall air flow per degree
HALL_FAN_POWER_KW = 50.0          # fans of the air handlers, constant speed
HALL_RECIRCULATION = 0.15         # share of hot exhaust air that reaches the inlets
HALL_COIL_UA_KW_PER_K = 92.0      # coils chosen for 10/16 C water and 30/20 C air
HALL_HEAT_STORAGE_KJ_PER_K = 10000.0  # air, racks and servers

# Chilled water pumps: two on duty, each with its own VFD
CHW_PUMP_FLOW_M3_PER_H = 100.0
CHW_PUMP_HEAD_M = 25.0
# Condenser water pumps: one for each running chiller, flow from the chiller data
CW_PUMP_FLOW_M3_PER_H = 150.0
CW_PUMP_HEAD_M = 20.0
PUMPS_ON_DUTY = 2
PUMP_EFFICIENCY = 0.65            # pump, motor and VFD together
PUMP_MIN_SPEED = 0.30             # lowest speed allowed by the VFD

# Cooling tower with a VFD on the fan
TOWER_DESIGN_HEAT_KW = 1300.0
TOWER_DESIGN_WET_BULB_C = 21.0
TOWER_DESIGN_APPROACH_K = 4.0
TOWER_AIR_KG_PER_S = 70.0
TOWER_FAN_POWER_KW = 22.0
TOWER_FAN_MIN_SPEED = 0.20
TOWER_WATER_SETPOINT_C = 20.0     # when only the chillers run

# Mixing valve for the condenser water (Stage 12). Too cold water in the condenser
# can stop the refrigerant flow of a chiller. The valve sends warm water from the
# condenser outlet back to its inlet. 18.3 C (65 F) is the usual target of such a
# valve in the manual of this chiller type, see docs/stages.md. The control holds
# 0.5 K more, so that small swings stay above the minimum.
# CONDENSER_SETPOINT_C = None is a plant without the valve, as in Stages 3 to 11.
CONDENSER_MIN_C = 18.3
CONDENSER_SETPOINT_C = 18.8
# ASSUMPTION: a small part of the water always goes to the tower.
MIXING_VALVE_MAX_SHARE = 0.95

# Heat exchanger for free cooling: 1100 kW, 16/10 C on one side, 8 C on the other
HX_UA_KW_PER_K = 344.0

# Chilled water storage tank
TANK_VOLUME_M3 = 200.0
TANK_MAX_FLOW_M3_PER_H = 60.0
TANK_LOSS_KW_PER_K = 0.05
TANK_ROOM_TEMP_C = 20.0

# Loads that count for the PUE but are not cooling, as a share of the IT load
UPS_LOSS_SHARE = 0.05
OTHER_LOSS_SHARE = 0.02           # transformers and distribution
LIGHTING_SHARE = 0.01

# Extra server power in warm air (Stage 10), see plant/servers.py. Share of the
# IT load per degree above the threshold. Published range, not measured here.
SERVER_FAN_THRESHOLD_C = 24.0
SERVER_FAN_SENSITIVITY_PER_K = {"low": 0.0035, "middle": 0.00425, "high": 0.0050}

# ---------------------------------------------------------------------------
# Baseline control (Stage 4). ASSUMPTION: typical fixed rules, see README.
# ---------------------------------------------------------------------------

TIME_STEP_H = 0.25                  # 15 minutes, the optimizer will use the same
BASELINE_CHW_SUPPLY_C = 10.0        # the temperature the hall coils are chosen for
STAGE_UP_LOAD_SHARE = 0.90          # next chiller above 90 % of the rated capacity
STAGE_DOWN_LOAD_SHARE = 0.80        # one less if the others stay below 80 %
CHILLER_RATED_KW = 815.8            # reference capacity in the chiller data set
FREE_COOLING_MARGIN_K = 1.0         # back to chillers 1 K below the calculated limit
FREE_COOLING_HYSTERESIS_K = 2.0     # free cooling starts 2 K below that
MIN_MODE_TIME_H = 1.0               # shortest time between two changes

# ---------------------------------------------------------------------------
# Live plant (Stage 5). ASSUMPTION: water volumes and delays of the equipment.
# ---------------------------------------------------------------------------

CHW_LOOP_VOLUME_M3 = 10.0
TOWER_BASIN_VOLUME_M3 = 15.0
CONDENSER_LOOP_VOLUME_M3 = 2.0      # water in the condensers and the mixing pipe
MIXING_VALVE_TRAVEL_S = 60.0        # from closed to fully open
VALVE_OPEN_S = 10.0                 # until a chiller valve lets water through
CHILLER_START_S = 10.0              # until the chiller reports that it runs
CHILLER_RAMP_S = 120.0              # to change the load by the full capacity
PUMP_START_S = 1.0
# The metal and water of the hall coils and the air on its way to the servers.
# Without it a gap of 1 s in the water flow would be felt at once.
HALL_COIL_DELAY_S = 20.0
FLOW_SWITCH_CHW_M3_PER_H = 0.9 * CHILLER_MIN_FLOW_M3_PER_H
FLOW_SWITCH_CW_M3_PER_H = 0.5 * CW_PUMP_FLOW_M3_PER_H

# ---------------------------------------------------------------------------
# Optimizer (Stage 6)
# ---------------------------------------------------------------------------

PLAN_FINE_STEPS = 4                 # the first hour in steps of 15 minutes
PLAN_HOURS = 24
PLAN_STRICT_PERIODS = 4             # yes/no decisions in the first hour
PLAN_INLET_LIMIT_C = 26.0           # 1 K below the limit, for slow changes
# Server inlet temperatures that the optimizer may choose (Stage 11). Below 24 C
# the server fans save nothing more, 26 C is the limit of the plan.
PLAN_INLET_SETPOINTS_C = [24.0, 24.5, 25.0, 25.5, 26.0]
TANK_MIN_SHARE = 0.06               # the PLC stops the tank at 5 % and 95 %
TANK_MAX_SHARE = 0.94
TANK_END_SHARE = 0.50               # planned level after 24 hours
# Change-over costs in the plan, so that the plant does not switch all the time.
# ASSUMPTION: they are only used for planning, not counted as energy.
CHILLER_START_COST_KWH = 15.0
SETPOINT_CHANGE_COST_KW_PER_K = 0.5
FREE_COOLING_START_COST_KWH = 25.0

# Error of the forecast. ASSUMPTION, no published value was found.
FORECAST_ERROR_NOW_K = 0.4          # standard deviation of the wet-bulb error
FORECAST_ERROR_24H_K = 1.5
FORECAST_ERROR_LOAD = 0.02          # share of the IT load
FORECAST_NEW_EVERY_H = 3
FORECAST_SEED = 2025
