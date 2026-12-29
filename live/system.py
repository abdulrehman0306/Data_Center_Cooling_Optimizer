"""The live system: weather, optimizer, control and plant running together.

The control is the PLC in TwinCAT or its Python copy. Process time does not have
to follow real time: run_at_speed can let it run faster.
"""

import time

import numpy as np
import pandas as pd

import settings
from control.closed_loop import ClosedLoop
from control.year_run import year_inputs
from live.events import EventLog
from optimizer.forecast import Forecast
from optimizer.planner import Planner
from plant.plant import other_loads_kw, pue

PLAN_EVERY_S = settings.TIME_STEP_H * 3600
FOLLOWS_OPTIMIZER = 2       # nMode of the PLC
FAN_SENSITIVITY = settings.SERVER_FAN_SENSITIVITY_PER_K["middle"]  # extra server power in warm air


class LiveSystem:
    def __init__(self, control, start, planner=None):
        """start: UTC time in a prepared weather year, for example "2025-08-14 10:00"."""
        self.start = pd.Timestamp(start, tz="UTC")
        self.inputs = year_inputs(weather_year=self.start.year).loc[self.start:]
        self.input_times_s = np.arange(len(self.inputs)) * PLAN_EVERY_S
        self.planner = planner or Planner()
        self.forecast = Forecast(self.inputs, with_error=True)
        self.plan = None
        self.plan_forecast = None       # (wet-bulb, IT load) of this plan
        self.plan_made_at_s = None
        self.optimizer_on = True
        self.energy_kwh = 0.0           # for cooling
        self.total_energy_kwh = 0.0     # servers, cooling and other loads

        self.loop = ClosedLoop(control)
        self.loop.plant.fan_sensitivity = FAN_SENSITIVITY
        self.loop.operator.bRemote = True
        self.log = EventLog()
        self._update_weather()

    @property
    def time_s(self):
        return self.loop.time_s

    @property
    def clock(self):
        """Time in the weather year (UTC)."""
        return self.start + pd.Timedelta(seconds=self.time_s)

    def _update_weather(self):
        plant = self.loop.plant
        plant.wet_bulb_c = float(np.interp(self.time_s, self.input_times_s, self.inputs["wet_bulb_c"]))
        plant.it_load_kw = float(np.interp(self.time_s, self.input_times_s, self.inputs["it_load_kw"]))
        self.air_temp_c = float(np.interp(self.time_s, self.input_times_s, self.inputs["temp_c"]))

    def _make_plan(self):
        """New plan for 24 hours. Its first 15 minutes become the setpoints."""
        loop = self.loop
        wet_bulbs, loads = self.forecast.at(int(self.time_s // PLAN_EVERY_S))
        wet_bulbs[0], loads[0] = loop.plant.wet_bulb_c, loop.plant.it_load_kw
        chillers, free_cooling = loop.optimizer.nChillers, loop.optimizer.bFreeCooling
        if loop.status and loop.status.nMode != FOLLOWS_OPTIMIZER:
            # The PLC did something else in the meantime, so start from that.
            chillers, free_cooling = loop.status.nChillersNeeded, loop.outputs.bFreeCoolingValve
        supply_c = loop.outputs.fChwSetpointC or settings.BASELINE_CHW_SUPPLY_C
        inlet_c = loop.outputs.fInletSetpointC or settings.SERVER_INLET_SETPOINT_C
        plan = self.planner.plan(wet_bulbs, loads, loop.plant.tank, chillers, free_cooling, supply_c, inlet_c)
        loop.optimizer.fChwSetpointC = plan.supply_c[0]
        loop.optimizer.fInletSetpointC = plan.inlet_setpoint_c[0]
        loop.optimizer.nChillers = int(plan.chillers[0])
        loop.optimizer.bFreeCooling = bool(plan.free_cooling[0])
        loop.optimizer.fTankFlowM3h = plan.tank_flow[0]
        self.plan = plan
        self.plan_forecast = (wet_bulbs, loads)
        self.plan_made_at_s = self.time_s

    def stop_optimizer(self):
        """Like a crash of the Python program: no more heartbeat and no new plans."""
        self.optimizer_on = False

    def start_optimizer(self):
        self.optimizer_on = True
        self.plan_made_at_s = None      # plan at once

    def step(self, step_s=1.0):
        """Weather, plan if it is time, control, plant, messages."""
        self._update_weather()
        plan_is_old = self.plan_made_at_s is None or self.time_s - self.plan_made_at_s >= PLAN_EVERY_S
        if self.optimizer_on and plan_is_old:
            self._make_plan()
        self.loop.optimizer_alive = self.optimizer_on
        self.loop.step(step_s)
        self.energy_kwh += self.cooling_power_kw() * step_s / 3600
        self.total_energy_kwh += self.total_power_kw() * step_s / 3600
        self.log.look(self.loop)

    def cooling_power_kw(self):
        return self.loop.plant.cooling_power_kw(self.loop.outputs)

    def total_power_kw(self):
        """Power of the whole site: servers with their fans, cooling and other loads."""
        it_power_kw = self.loop.plant.it_power_kw()
        return it_power_kw + self.cooling_power_kw() + other_loads_kw(it_power_kw)

    def values(self):
        """The most important values now, for the log file and the dashboard."""
        plant, status, outputs = self.loop.plant, self.loop.status, self.loop.outputs
        power_kw = self.cooling_power_kw()
        return {
            "time_s": self.time_s,
            "wet_bulb_c": plant.wet_bulb_c,
            "it_load_kw": plant.it_load_kw,
            "server_inlet_c": plant.server_inlet_c,
            "chw_supply_c": plant.chw_supply_c,
            "chw_setpoint_c": outputs.fChwSetpointC,
            "inlet_setpoint_c": outputs.fInletSetpointC,
            "tower_water_c": plant.tower_water_c,
            "condenser_in_c": plant.condenser_in_c,
            "mixing_valve_percent": outputs.fMixingValve,
            "chiller_cooling_kw": plant.chiller_cooling_kw,
            "free_cooling_kw": plant.free_cooling_kw,
            "chillers_running": len(self.loop.chillers_running()),
            "chillers_needed": status.nChillersNeeded,
            "tank_cold_m3": plant.tank.cold_m3,
            "tank_flow_m3_per_h": plant.tank_flow,
            "cooling_power_kw": power_kw,
            "server_fan_extra_kw": plant.server_fan_extra_kw,
            "total_power_kw": self.total_power_kw(),
            "pue": pue(plant.it_power_kw(), power_kw),
            "control_mode": status.nMode,
        }


class Pace:
    """Keeps process time at a chosen multiple of real time.

    speed 30 = 30 seconds of the plant in one second. speed 0 = as fast as
    possible. If the computer is too slow for the speed, the system only gets
    slower. No step is left out, so the result stays the same.
    """

    def __init__(self, speed):
        self.set_speed(speed)

    def set_speed(self, speed):
        self.speed = speed
        self.next_at = time.monotonic()

    def wait(self, step_s):
        if not self.speed:
            return
        self.next_at += step_s / self.speed
        pause_s = self.next_at - time.monotonic()
        if pause_s > 0:
            time.sleep(pause_s)
        else:
            self.next_at = time.monotonic()     # do not try to catch up
