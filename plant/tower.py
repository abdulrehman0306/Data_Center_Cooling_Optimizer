"""Cooling tower with a variable speed fan.

Model: Merkel's theory as used in EnergyPlus. The moist air is treated as a gas
whose "temperature" is its wet-bulb temperature. Then the tower is a normal
counterflow heat exchanger between the water and the air. The size UA changes
with water flow^0.4 and air flow^0.6 (Braun 1989).
"""

import math

import settings
from plant.heat_exchange import effectiveness
from plant.pumps import heat_flow_kw_per_k

AIR_PRESSURE_HPA = 1005.0  # mean of the weather year


def saturated_air_enthalpy_kj_per_kg(temp_c):
    """Heat content of saturated air. It rises faster and faster with temperature."""
    # Same formula as in inputs/wet_bulb.py, written with math because it is
    # called very often and math is faster than numpy for single numbers.
    vapour_hpa = 6.112 * math.exp(17.62 * temp_c / (243.12 + temp_c))
    water_share = 0.622 * vapour_hpa / (AIR_PRESSURE_HPA - vapour_hpa)
    return 1.006 * temp_c + water_share * (2501 + 1.86 * temp_c)


def tower_heat_kw(water_in_c, wet_bulb_c, water_flow_kw_per_k, fan_speed, ua_design_kw_per_k):
    """Heat that the tower takes out of the water in kW."""
    if water_in_c <= wet_bulb_c or fan_speed <= 0:
        return 0.0
    air_kg_per_s = settings.TOWER_AIR_KG_PER_S * fan_speed
    design_water = heat_flow_kw_per_k(settings.CW_PUMP_FLOW_M3_PER_H * settings.PUMPS_ON_DUTY)
    ua = ua_design_kw_per_k * (water_flow_kw_per_k / design_water) ** 0.4 * fan_speed**0.6

    # The heat needed to warm the air depends on its leaving temperature, which
    # is not known yet. A few repetitions are enough to find it.
    inlet_enthalpy = saturated_air_enthalpy_kj_per_kg(wet_bulb_c)
    air_out_c = (water_in_c + wet_bulb_c) / 2.0
    heat_kw = 0.0
    for _ in range(5):
        rise_k = max(air_out_c - wet_bulb_c, 0.01)
        heat_per_kg_k = (saturated_air_enthalpy_kj_per_kg(wet_bulb_c + rise_k) - inlet_enthalpy) / rise_k
        air_flow_kw_per_k = air_kg_per_s * heat_per_kg_k
        # UA is defined for dry air, moist air takes up more heat per degree.
        moist_ua = ua * heat_per_kg_k / 1.006
        share = effectiveness(moist_ua, water_flow_kw_per_k, air_flow_kw_per_k)
        heat_kw = share * min(water_flow_kw_per_k, air_flow_kw_per_k) * (water_in_c - wet_bulb_c)
        air_out_c = wet_bulb_c + heat_kw / air_flow_kw_per_k
    return heat_kw


def bisect(function, low, high, steps=24):
    """Find where a rising function crosses zero between low and high."""
    for _ in range(steps):
        middle = (low + high) / 2.0
        if function(middle) > 0:
            high = middle
        else:
            low = middle
    return (low + high) / 2.0


def design_ua_kw_per_k():
    """Size of the tower that just reaches the design point at full fan speed."""
    water_flow = heat_flow_kw_per_k(settings.CW_PUMP_FLOW_M3_PER_H * settings.PUMPS_ON_DUTY)
    water_out_c = settings.TOWER_DESIGN_WET_BULB_C + settings.TOWER_DESIGN_APPROACH_K
    water_in_c = water_out_c + settings.TOWER_DESIGN_HEAT_KW / water_flow

    def missing_heat(ua):
        heat = tower_heat_kw(water_in_c, settings.TOWER_DESIGN_WET_BULB_C, water_flow, 1.0, ua)
        return heat - settings.TOWER_DESIGN_HEAT_KW

    return bisect(missing_heat, 1.0, 2000.0)


TOWER_UA_KW_PER_K = design_ua_kw_per_k()


def fan_speed_for(heat_kw, water_out_c, wet_bulb_c, water_flow_kw_per_k):
    """Fan speed (0 to 1) that cools the water to water_out_c."""
    water_in_c = water_out_c + heat_kw / water_flow_kw_per_k

    def surplus(speed):
        return tower_heat_kw(water_in_c, wet_bulb_c, water_flow_kw_per_k, speed, TOWER_UA_KW_PER_K) - heat_kw

    return bisect(surplus, 0.0, 1.0)


def fan_power_kw(fan_speed):
    """Fan power in kW. The affinity laws hold for fans as for pumps."""
    if fan_speed <= 0:
        return 0.0
    speed = max(fan_speed, settings.TOWER_FAN_MIN_SPEED)
    return settings.TOWER_FAN_POWER_KW * speed**3
