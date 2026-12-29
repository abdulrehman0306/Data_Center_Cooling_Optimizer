"""What the baseline would need in the same weather, next to the live system.

The baseline is calculated with the steady state model of the year runs. So this
is a comparison of a live plant with a calculated one, good for a rough view. The
exact comparison is the full year.
"""

import settings
from control.baseline import BaselineState, baseline_step, free_cooling_limits_c
from plant.plant import plant_step

HIGHEST_IT_LOAD_KW = 1050
NEW_VALUE_EVERY_S = 60


class BaselineBeside:
    def __init__(self):
        self.limits_c = free_cooling_limits_c(settings.BASELINE_CHW_SUPPLY_C, HIGHEST_IT_LOAD_KW)
        self.state = BaselineState()
        self.decided_at_s = None
        self.calculated_at_s = None
        self.power_kw = 0.0
        self.energy_kwh = 0.0
        self.total_power_kw = 0.0       # servers, cooling and other loads
        self.total_energy_kwh = 0.0

    def look(self, system, step_s):
        """Called after each step of the live system."""
        now_s, plant = system.time_s, system.loop.plant
        step_h = settings.TIME_STEP_H
        if self.decided_at_s is None or now_s - self.decided_at_s >= step_h * 3600:
            self.state = baseline_step(self.state, system.air_temp_c, plant.it_load_kw, self.limits_c, step_h)
            self.decided_at_s = now_s
            self.calculated_at_s = None
        if self.calculated_at_s is None or now_s - self.calculated_at_s >= NEW_VALUE_EVERY_S:
            result = plant_step(plant.it_load_kw, plant.wet_bulb_c, settings.BASELINE_CHW_SUPPLY_C,
                                self.state.chillers_on, self.state.free_cooling_on,
                                fan_sensitivity=plant.fan_sensitivity)
            self.power_kw = result["cooling_power_kw"]
            self.total_power_kw = result["total_power_kw"]
            self.calculated_at_s = now_s
        self.energy_kwh += self.power_kw * step_s / 3600
        self.total_energy_kwh += self.total_power_kw * step_s / 3600
