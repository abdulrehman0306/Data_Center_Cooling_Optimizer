"""Server hall: heat, chilled water coils and server inlet temperature.

Simplified: the whole hall has one supply air and one return air temperature.
Part of the hot exhaust air flows back to the server inlets (recirculation), so
the inlet is a bit warmer than the air that leaves the coils.
"""

import settings
from plant.heat_exchange import effectiveness
from plant.pumps import heat_flow_kw_per_k
from plant.tower import bisect

MAX_FLOW_M3_PER_H = settings.CHW_PUMP_FLOW_M3_PER_H * settings.PUMPS_ON_DUTY
MIN_FLOW_M3_PER_H = MAX_FLOW_M3_PER_H * settings.PUMP_MIN_SPEED


def hall_heat_kw(it_load_kw):
    """Heat for the chilled water: all IT power and the hall fans become heat."""
    return it_load_kw + settings.HALL_FAN_POWER_KW


def coil_cooling_kw(return_air_c, chw_supply_c, flow_m3_per_h):
    """Heat that the coils take out of the return air in kW."""
    water = heat_flow_kw_per_k(flow_m3_per_h)
    share = effectiveness(settings.HALL_COIL_UA_KW_PER_K, water, settings.HALL_AIR_KW_PER_K)
    return share * min(water, settings.HALL_AIR_KW_PER_K) * (return_air_c - chw_supply_c)


def server_inlet_c(return_air_c, cooling_kw):
    """Air temperature at the server inlets in C."""
    supply_air_c = return_air_c - cooling_kw / settings.HALL_AIR_KW_PER_K
    return supply_air_c + settings.HALL_RECIRCULATION * (return_air_c - supply_air_c)


def steady_inlet_c(heat_kw, chw_supply_c, flow_m3_per_h):
    """Server inlet temperature when the coils remove exactly the heat."""
    water = heat_flow_kw_per_k(flow_m3_per_h)
    share = effectiveness(settings.HALL_COIL_UA_KW_PER_K, water, settings.HALL_AIR_KW_PER_K)
    return_air_c = chw_supply_c + heat_kw / (share * min(water, settings.HALL_AIR_KW_PER_K))
    return server_inlet_c(return_air_c, heat_kw)


def needed_flow_m3_per_h(heat_kw, chw_supply_c):
    """Water flow that holds the server inlet setpoint, within the pump limits.

    Warmer chilled water needs more flow. At the largest flow the inlet
    temperature starts to rise above the setpoint.
    """
    def too_much_flow(flow):
        return settings.SERVER_INLET_SETPOINT_C - steady_inlet_c(heat_kw, chw_supply_c, flow)

    return bisect(too_much_flow, MIN_FLOW_M3_PER_H, MAX_FLOW_M3_PER_H)


def hall_step(return_air_c, it_load_kw, chw_supply_c, flow_m3_per_h, step_s):
    """Return air temperature after a short time step, for faults and trips.

    The difference between heat and cooling warms the air, racks and servers.
    """
    cooling_kw = coil_cooling_kw(return_air_c, chw_supply_c, flow_m3_per_h)
    surplus_kw = hall_heat_kw(it_load_kw) - cooling_kw
    return return_air_c + surplus_kw * step_s / settings.HALL_HEAT_STORAGE_KJ_PER_K
