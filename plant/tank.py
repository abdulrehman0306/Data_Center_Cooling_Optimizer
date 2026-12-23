"""Chilled water storage tank with a cold layer below and a warm layer above.

Cold water is heavier, so the two layers stay apart. Charging pushes cold water
in at the bottom and warm water out at the top. Discharging does the opposite.
"""

from dataclasses import dataclass

import settings

KWH_PER_M3_K = (
    settings.WATER_DENSITY_KG_PER_M3 * settings.WATER_HEAT_CAPACITY_KJ_PER_KG_K / 3600.0
)


@dataclass
class Tank:
    cold_m3: float
    cold_c: float
    warm_c: float

    @property
    def warm_m3(self):
        return settings.TANK_VOLUME_M3 - self.cold_m3

    def heat_content_kwh(self):
        """Heat in the water, counted from 0 C. Used for the energy balance."""
        return KWH_PER_M3_K * (self.cold_m3 * self.cold_c + self.warm_m3 * self.warm_c)


def possible_flow_m3_per_h(tank, wanted_flow_m3_per_h, step_h):
    """Limit the flow to the pipe size and to the water that is left.

    Positive = charging, negative = discharging.
    """
    limit = settings.TANK_MAX_FLOW_M3_PER_H
    flow = min(max(wanted_flow_m3_per_h, -limit), limit)
    return min(max(flow, -tank.cold_m3 / step_h), tank.warm_m3 / step_h)


def tank_step(tank, flow_m3_per_h, chw_supply_c, chw_return_c, step_h):
    """Return the tank after one time step and the heat gained from the room."""
    moved = abs(flow_m3_per_h) * step_h
    cold_m3, warm_m3 = tank.cold_m3, tank.warm_m3
    cold_c, warm_c = tank.cold_c, tank.warm_c

    if flow_m3_per_h > 0:
        cold_c = (cold_m3 * cold_c + moved * chw_supply_c) / (cold_m3 + moved)
        cold_m3 += moved
    elif flow_m3_per_h < 0:
        warm_c = (warm_m3 * warm_c + moved * chw_return_c) / (warm_m3 + moved)
        cold_m3 -= moved
    warm_m3 = settings.TANK_VOLUME_M3 - cold_m3

    # Small heat gain through the insulation, spread over both layers.
    mean_c = (cold_m3 * cold_c + warm_m3 * warm_c) / settings.TANK_VOLUME_M3
    gain_kwh = settings.TANK_LOSS_KW_PER_K * (settings.TANK_ROOM_TEMP_C - mean_c) * step_h
    warming_k = gain_kwh / (KWH_PER_M3_K * settings.TANK_VOLUME_M3)
    return Tank(cold_m3, cold_c + warming_k, warm_c + warming_k), gain_kwh
