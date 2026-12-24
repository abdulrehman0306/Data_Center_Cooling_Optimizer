"""The whole cooling plant for one time step in steady state.

Water path: hall -> free cooling heat exchanger -> chillers -> hall.
Tower water path: tower -> free cooling heat exchanger -> mixing valve -> pumps
-> chillers -> tower. When the water is too cold for the chillers, the mixing
valve takes a part of the warm water behind the chillers instead. Then less water
goes over the tower and the heat exchanger, which costs some free cooling.
"""

from functools import lru_cache

import settings
from plant.chiller import chiller_capacity_kw, chiller_power_kw
from plant.hall import hall_heat_kw, needed_flow_m3_per_h, steady_inlet_c
from plant.heat_exchange import effectiveness
from plant.pumps import heat_flow_kw_per_k, pump_power_kw
from plant.servers import server_fan_extra_kw
from plant.tower import (
    TOWER_UA_KW_PER_K,
    bisect,
    fan_power_kw,
    fan_speed_for,
    tower_heat_kw,
)


def hx_heat_per_degree(chw_flow, cw_flow):
    """Heat over the free cooling heat exchanger per degree between its inlets."""
    return effectiveness(settings.HX_UA_KW_PER_K, chw_flow, cw_flow) * min(chw_flow, cw_flow)


def tower_loop(cooling_kw, chw_supply_c, chw_return_c, chw_flow, cw_flow, chillers_on, free_cooling_on, wet_bulb_c, tower_setpoint_c):
    """Find the tower water temperature at which all heat flows fit together.

    Returns a dictionary with the free cooling and chiller share, the chiller
    power, the tower water temperature, the fan speed and the mixing share.
    """
    setpoint_c = settings.CONDENSER_SETPOINT_C

    def free_cooling(tower_water_c, mixing_share):
        """Heat over the heat exchanger and water temperature behind it."""
        if not free_cooling_on:
            return 0.0, tower_water_c
        tower_flow = cw_flow * (1 - mixing_share)
        hx = hx_heat_per_degree(chw_flow, tower_flow)
        free_kw = min(max(hx * (chw_return_c - tower_water_c), 0.0), cooling_kw)
        return free_kw, tower_water_c + free_kw / tower_flow

    def chiller_loads(needed_kw, condenser_in_c):
        """Cooling and electric power of all running chillers."""
        if chillers_on == 0:
            return 0.0, 0.0
        limit = chillers_on * chiller_capacity_kw(chw_supply_c, condenser_in_c)
        chiller_kw = min(needed_kw, limit)
        return chiller_kw, chillers_on * chiller_power_kw(chiller_kw / chillers_on, chw_supply_c, condenser_in_c)

    def mixed_c(tower_water_c, mixing_share, condenser_c):
        """Water temperature behind the mixing valve.

        The mix is share x outlet + (1 - share) x tower side, and the outlet is
        the mix plus the heat of the chillers. Solved for the mix.
        """
        free_kw, tower_side_c = free_cooling(tower_water_c, mixing_share)
        heat_kw = sum(chiller_loads(cooling_kw - free_kw, condenser_c))
        return tower_side_c + mixing_share / (1 - mixing_share) * heat_kw / cw_flow

    def mixing(tower_water_c):
        """Share of warm water that the valve needs, and the mixed temperature."""
        free_kw, tower_side_c = free_cooling(tower_water_c, 0.0)
        nothing_to_do = setpoint_c is None or chillers_on == 0 or cooling_kw - free_kw <= 0
        if nothing_to_do or tower_side_c >= setpoint_c:
            return 0.0, tower_side_c
        most = settings.MIXING_VALVE_MAX_SHARE
        if mixed_c(tower_water_c, most, setpoint_c) < setpoint_c:
            return most, mixed_c(tower_water_c, most, setpoint_c)   # still too cold
        share = bisect(lambda s: mixed_c(tower_water_c, s, setpoint_c) - setpoint_c, 0.0, most)
        return share, setpoint_c

    def loads_at(tower_water_c):
        mixing_share, condenser_in_c = mixing(tower_water_c)
        free_kw, tower_side_c = free_cooling(tower_water_c, mixing_share)
        chiller_kw, power_kw = chiller_loads(cooling_kw - free_kw, condenser_in_c)
        return {
            "mixing_share": mixing_share,
            "free_cooling_kw": free_kw,
            "chiller_cooling_kw": chiller_kw,
            "chiller_power_kw": power_kw,
            "condenser_in_c": condenser_in_c,
            "rejected_kw": free_kw + chiller_kw + power_kw,
        }

    def surplus(tower_water_c):
        loads = loads_at(tower_water_c)
        rejected_kw = loads["rejected_kw"]
        tower_flow = cw_flow * (1 - loads["mixing_share"])
        water_in_c = tower_water_c + rejected_kw / tower_flow
        return tower_heat_kw(water_in_c, wet_bulb_c, tower_flow, 1.0, TOWER_UA_KW_PER_K) - rejected_kw

    # Coldest water with the fan at full speed.
    coldest_c = bisect(surplus, wet_bulb_c, wet_bulb_c + 50.0)

    # Colder water than needed only costs fan power.
    wanted_c = tower_setpoint_c
    if free_cooling_on:
        wanted_c = chw_return_c - cooling_kw / hx_heat_per_degree(chw_flow, cw_flow)
    tower_water_c = max(coldest_c, wanted_c)

    result = loads_at(tower_water_c)
    result["tower_water_c"] = tower_water_c
    result["fan_speed"] = 1.0
    if tower_water_c > coldest_c:
        tower_flow = cw_flow * (1 - result["mixing_share"])
        result["fan_speed"] = fan_speed_for(result["rejected_kw"], tower_water_c, wet_bulb_c, tower_flow)
    return result


@lru_cache(maxsize=10000)
def hall_water(heat_kw, chw_supply_c, discharge, tank_cold_c, inlet_setpoint_c):
    """Water temperature and flow in m3/h that the hall gets to remove its heat.

    The last results are kept, because the power table asks for the same hall
    again with every outdoor temperature.
    """
    # When the tank discharges, its cold water mixes into the supply.
    hall_supply_c = chw_supply_c
    hall_flow = needed_flow_m3_per_h(heat_kw, hall_supply_c, inlet_setpoint_c)
    if discharge > 0:
        for _ in range(20):
            share = min(discharge / hall_flow, 1.0)
            hall_supply_c = share * tank_cold_c + (1 - share) * chw_supply_c
            hall_flow = needed_flow_m3_per_h(heat_kw, hall_supply_c, inlet_setpoint_c)
        if discharge > hall_flow:
            raise ValueError("The tank discharges more water than the hall takes")
    return hall_supply_c, hall_flow


def plant_step(it_load_kw, wet_bulb_c, chw_supply_c, chillers_on, free_cooling_on,
               tower_setpoint_c=settings.TOWER_WATER_SETPOINT_C, tank_flow_m3_per_h=0.0, tank=None,
               fan_sensitivity=0.0, inlet_setpoint_c=settings.SERVER_INLET_SETPOINT_C):
    """Calculate one steady state of the plant.

    Inputs: IT load in kW, wet-bulb and chilled water supply temperature in C,
    number of running chillers, free cooling on or off, tank flow in m3/h
    (positive = charging). fan_sensitivity is the extra server power per degree
    above 24 C as a share of the IT load, 0 = servers without this effect, as in
    the results of Stages 3 to 9. inlet_setpoint_c is the server inlet
    temperature that the hall control holds, if the water is cold enough. Returns a dictionary, powers in kW.
    """
    discharge = max(-tank_flow_m3_per_h, 0.0)
    charge = max(tank_flow_m3_per_h, 0.0)

    # Warm air makes the servers use more power, and this power is again heat
    # that warms the air. A few rounds are enough until both fit together.
    fan_extra_kw = 0.0
    for _ in range(50):
        heat_kw = hall_heat_kw(it_load_kw + fan_extra_kw)
        hall_supply_c, hall_flow = hall_water(
            heat_kw, chw_supply_c, discharge, tank.cold_c if tank else None, inlet_setpoint_c)
        inlet_c = steady_inlet_c(heat_kw, hall_supply_c, hall_flow)
        new_extra_kw = server_fan_extra_kw(it_load_kw, inlet_c, fan_sensitivity)
        if abs(new_extra_kw - fan_extra_kw) < 0.0001:
            break
        fan_extra_kw = new_extra_kw

    hall_return_c = hall_supply_c + heat_kw / heat_flow_kw_per_k(hall_flow)

    # The plant cools what the hall sends back, plus the water for charging.
    warm_flow = hall_flow + charge - discharge
    # If the hall takes less water than the running chillers need, a bypass valve
    # sends some cold water straight back to them.
    bypass_flow = max(chillers_on * settings.CHILLER_MIN_FLOW_M3_PER_H - warm_flow, 0.0)
    plant_flow = warm_flow + bypass_flow
    plant_return_c = (
        (hall_flow - discharge) * hall_return_c
        + charge * (tank.warm_c if tank else 0.0)
        + bypass_flow * chw_supply_c
    ) / plant_flow
    chw_flow = heat_flow_kw_per_k(plant_flow)
    cooling_kw = chw_flow * (plant_return_c - chw_supply_c)

    # Free cooling alone still needs the tower pumps.
    cw_pumps = chillers_on
    if free_cooling_on:
        cw_pumps = settings.PUMPS_ON_DUTY
    result = {
        "free_cooling_kw": 0.0, "chiller_cooling_kw": 0.0, "chiller_power_kw": 0.0,
        "rejected_kw": 0.0, "condenser_in_c": None, "tower_water_c": None, "fan_speed": 0.0,
        "mixing_share": 0.0,
    }
    if cw_pumps > 0 and cooling_kw > 0:
        cw_flow = heat_flow_kw_per_k(cw_pumps * settings.CW_PUMP_FLOW_M3_PER_H)
        result = tower_loop(cooling_kw, chw_supply_c, plant_return_c, chw_flow, cw_flow,
                            chillers_on, free_cooling_on, wet_bulb_c, tower_setpoint_c)

    # The pumps move the larger of the two flows: hall or plant.
    pumped_flow = max(hall_flow, plant_flow)
    result["chw_pump_power_kw"] = settings.PUMPS_ON_DUTY * pump_power_kw(
        pumped_flow / settings.PUMPS_ON_DUTY, settings.CHW_PUMP_FLOW_M3_PER_H, settings.CHW_PUMP_HEAD_M)
    result["cw_pump_power_kw"] = cw_pumps * pump_power_kw(
        settings.CW_PUMP_FLOW_M3_PER_H, settings.CW_PUMP_FLOW_M3_PER_H, settings.CW_PUMP_HEAD_M)
    result["tower_fan_power_kw"] = fan_power_kw(result["fan_speed"])
    result["hall_fan_power_kw"] = settings.HALL_FAN_POWER_KW
    result["cooling_power_kw"] = (
        result["chiller_power_kw"] + result["chw_pump_power_kw"] + result["cw_pump_power_kw"]
        + result["tower_fan_power_kw"] + result["hall_fan_power_kw"]
    )

    result["heat_kw"] = heat_kw
    result["cooling_needed_kw"] = cooling_kw
    # More than zero means the plant cannot hold the supply temperature.
    result["missing_cooling_kw"] = cooling_kw - result["free_cooling_kw"] - result["chiller_cooling_kw"]
    result["hall_flow_m3_per_h"] = hall_flow
    result["plant_flow_m3_per_h"] = plant_flow
    result["bypass_flow_m3_per_h"] = bypass_flow
    result["hall_supply_c"] = hall_supply_c
    result["hall_return_c"] = hall_return_c
    result["plant_return_c"] = plant_return_c
    result["server_inlet_c"] = inlet_c
    result["server_fan_extra_kw"] = fan_extra_kw
    add_site_power(result, it_load_kw + fan_extra_kw)
    return result


def add_site_power(result, it_power_kw):
    """Add the two numbers for the whole site: total power and PUE.

    it_power_kw is what the meter of the servers shows, with their fans.
    """
    result["it_power_kw"] = it_power_kw
    result["total_power_kw"] = it_power_kw + result["cooling_power_kw"] + other_loads_kw(it_power_kw)
    result["pue"] = pue(it_power_kw, result["cooling_power_kw"])


def other_loads_kw(it_load_kw):
    """UPS losses, distribution losses and lighting. ASSUMED shares of the IT power."""
    share = settings.UPS_LOSS_SHARE + settings.OTHER_LOSS_SHARE + settings.LIGHTING_SHARE
    return it_load_kw * share


def pue(it_load_kw, cooling_power_kw):
    """Power usage effectiveness: all power of the site divided by the IT power."""
    return (it_load_kw + cooling_power_kw + other_loads_kw(it_load_kw)) / it_load_kw
