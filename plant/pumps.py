"""Pumps and fans on variable frequency drives (affinity laws)."""

import settings


def heat_flow_kw_per_k(flow_m3_per_h):
    """Heat that a water flow carries for each degree, in kW/K."""
    kg_per_s = flow_m3_per_h * settings.WATER_DENSITY_KG_PER_M3 / 3600.0
    return kg_per_s * settings.WATER_HEAT_CAPACITY_KJ_PER_KG_K


def pump_design_power_kw(flow_m3_per_h, head_m):
    """Electric power of a pump at full speed: flow x pressure / efficiency."""
    pressure_kpa = settings.WATER_DENSITY_KG_PER_M3 * 9.81 * head_m / 1000.0
    return flow_m3_per_h / 3600.0 * pressure_kpa / settings.PUMP_EFFICIENCY


def pump_power_kw(flow_m3_per_h, design_flow_m3_per_h, head_m):
    """Electric power of one pump on a VFD in kW.

    Affinity laws: flow follows the speed, power follows the speed cubed. Half
    the speed needs only one eighth of the power.
    """
    if flow_m3_per_h <= 0:
        return 0.0
    speed = max(flow_m3_per_h / design_flow_m3_per_h, settings.PUMP_MIN_SPEED)
    return pump_design_power_kw(design_flow_m3_per_h, head_m) * speed**3
