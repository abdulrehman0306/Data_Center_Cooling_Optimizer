"""Runs the live system in its own thread and takes orders from the dashboard.

Only this thread touches the plant and the PLC. The web server puts orders into a
queue and reads the last snapshot, so nothing is changed in the middle of a step.
"""

import queue
import threading
import time
import traceback

import settings
from dashboard import snapshot
from live.comparison import BaselineBeside
from live.scenarios import SCENARIOS, WARM_UP_H, WARM_UP_STEP_S, ScenarioRun, make_control, scenario_start
from live.system import LiveSystem, Pace
from optimizer.planner import Planner
from plant.plant import pue

SPEEDS = (1, 10, 30, 300)
LIVE_START = "2025-04-15 04:00"     # a day with free cooling, chiller and tank
SNAPSHOT_EVERY_S = 0.25
TREND_EVERY_S = 30
TREND_LENGTH = 241                  # 2 hours


class Runner(threading.Thread):
    def __init__(self, use_copy, make=make_control):
        super().__init__(daemon=True)
        self.use_copy = use_copy
        self.make_control = make
        self.orders = queue.Queue()
        self.latest = {"phase": "starting", "text": "Preparing the optimizer", "percent": 0}
        self.stopping = False

        self.control = None
        self.system = None
        self.scenario = None            # ScenarioRun, or None
        self.result = None              # summary of the last scenario
        self.paused = False
        self.pace = Pace(30)

    # --- Called by the web server ----------------------------------------------

    def order(self, message):
        """Check an order from the browser and put it into the queue."""
        what, value = message.get("do"), message.get("value")
        allowed = (
            what in ("live", "acknowledge", "reset", "repair")
            or (what == "pause" and isinstance(value, bool))
            or (what == "speed" and value in SPEEDS)
            or (what == "scenario" and isinstance(value, str) and value in SCENARIOS)
        )
        if allowed:
            self.orders.put((what, value))
        return allowed

    def stop(self):
        self.stopping = True
        self.join(timeout=10)

    # --- The thread ------------------------------------------------------------

    def run(self):
        try:
            self.planner = Planner()
            self._start_system(None)
        except Exception as error:
            self._show_error(error)
        while not self.stopping:
            try:
                self._handle_orders()
                self._go_on()
            except Exception as error:
                self._show_error(error)
        if self.control:
            self.control.close()

    def _show_error(self, error):
        """The system stands still until the operator starts it again."""
        traceback.print_exc()
        self.system = None
        self.latest = {"phase": "error", "text": f"{type(error).__name__}: {error}"}

    def _handle_orders(self):
        while not self.orders.empty():
            what, value = self.orders.get()
            if what == "speed":
                self.pace.set_speed(value)
            elif what == "pause":
                self.paused = value
                self.pace.set_speed(self.pace.speed)
            elif what in ("live", "scenario"):
                self._start_system(value if what == "scenario" else None)
            elif self.system:
                self._operator_order(what)

    def _operator_order(self, what):
        operator, plant, log = self.system.loop.operator, self.system.loop.plant, self.system.log
        if what == "acknowledge":
            operator.bAcknowledge = True
            log.add(self.system.time_s, "Operator: alarms acknowledged")
        elif what == "reset":
            operator.bReset = True
            log.add(self.system.time_s, "Operator: reset of the trips")
        elif what == "repair":
            for faults in (plant.chiller_fault, plant.chw_pump_fault, plant.cw_pump_fault):
                faults[:] = [False] * 3
            log.add(self.system.time_s, "Operator: faulty units repaired")

    def _start_system(self, scenario_name):
        """New plant and restarted PLC, warmed up. Always from the same state."""
        self.system = None
        self.scenario = self.result = None
        self.paused = False
        self.latest = {"phase": "starting", "text": "Restarting the PLC and the plant", "percent": 0}
        if self.control:
            self.control.close()
            self.control = None
        self.control = self.make_control(self.use_copy)
        start = scenario_start(scenario_name) if scenario_name else LIVE_START
        system = LiveSystem(self.control, start, self.planner)
        self.baseline = BaselineBeside()
        self.trend = []
        self.alarm_since_s = {}

        steps = round(WARM_UP_H * 3600 / WARM_UP_STEP_S)
        for i in range(steps):
            system.step(WARM_UP_STEP_S)
            self.baseline.look(system, WARM_UP_STEP_S)
            self._remember(system)
            if i % 20 == 0:
                self.latest = {"phase": "starting", "percent": round(100 * i / steps),
                               "text": f"Warming up the plant, {WARM_UP_H} hours before the start"}
                if self.stopping:
                    return
        system.log.events.clear()
        system.energy_kwh = system.total_energy_kwh = 0.0
        self.baseline.energy_kwh = self.baseline.total_energy_kwh = 0.0
        self.system = system
        if scenario_name:
            self.scenario = ScenarioRun(scenario_name, system)
        self.pace.set_speed(self.pace.speed)
        self.snapshot_at = 0.0
        self.speed_from = (time.monotonic(), system.time_s)
        self.real_speed = 0.0

    def _go_on(self):
        """One step, or a short wait."""
        if self.system is None:
            time.sleep(0.1)
            return
        if self.paused:
            self.control.hold()
            self._publish()
            time.sleep(0.5)
            return
        running = self.scenario and not self.result
        if running:
            step_s = self.scenario.scenario.step_s
            self.scenario.step()
        else:
            step_s = 1.0
            self.system.step(step_s)
        self.baseline.look(self.system, step_s)
        self._remember(self.system)
        if running and self.scenario.is_over():
            self.result = self.scenario.summary()
        if time.monotonic() - self.snapshot_at >= SNAPSHOT_EVERY_S:
            self._publish()
        self.pace.wait(step_s)

    def _remember(self, system):
        snapshot.note_alarm_times(system, self.alarm_since_s)
        if system.time_s % TREND_EVERY_S == 0:
            plant = system.loop.plant
            self.trend.append([system.time_s, round(plant.server_inlet_c, 2), round(plant.chw_supply_c, 2)])
            self.trend = self.trend[-TREND_LENGTH:]

    def _measure_speed(self):
        """The speed that is really reached, over about 2 seconds."""
        now, since = time.monotonic(), self.speed_from
        if now - since[0] >= 2.0:
            self.real_speed = (self.system.time_s - since[1]) / (now - since[0])
            self.speed_from = (now, self.system.time_s)

    def _publish(self):
        """Build a new snapshot. Replacing the whole dictionary is safe for readers."""
        self.snapshot_at = time.monotonic()
        self._measure_speed()
        system, plant = self.system, self.system.loop.plant
        power_kw = system.cooling_power_kw()
        scenario = None
        if self.scenario:
            scenario = {
                "name": self.scenario.name,
                "title": self.scenario.scenario.title,
                "percent": min(100, round(100 * self.scenario.seconds / (self.scenario.scenario.hours * 3600))),
                "result": self.result,
            }
        self.latest = {
            "phase": "paused" if self.paused else "running",
            "controller": "Python copy of the PLC" if self.use_copy else "TwinCAT PLC",
            "clock": system.clock.isoformat(),
            "speed": self.pace.speed,
            "real_speed": round(self.real_speed),
            "top": {
                "pue": round(pue(plant.it_power_kw(), power_kw), 3),
                "total_kwh": round(system.total_energy_kwh, 1),
                "total_power_kw": round(system.total_power_kw()),
                "cooling_power_kw": round(power_kw),
                "server_fan_extra_kw": round(plant.server_fan_extra_kw, 1),
                "air_temp_c": round(system.air_temp_c, 1),
                "wet_bulb_c": round(plant.wet_bulb_c, 1),
                "mode": snapshot.operating_mode(system),
                "control_mode": system.loop.status.nMode,
            },
            "plant": snapshot.plant_values(system),
            "plan": snapshot.plan_values(system),
            "trend": [[round((t - system.time_s) / 60, 1), inlet, supply] for t, inlet, supply in self.trend],
            "alarms": snapshot.alarm_list(system, self.alarm_since_s),
            "messages": snapshot.message_list(system),
            "scenario": scenario,
            "compare": {
                "optimizer_kw": round(power_kw),
                "baseline_kw": round(self.baseline.power_kw),
                "optimizer_kwh": round(system.energy_kwh, 1),
                "baseline_kwh": round(self.baseline.energy_kwh, 1),
                "optimizer_total_kwh": round(system.total_energy_kwh, 1),
                "baseline_total_kwh": round(self.baseline.total_energy_kwh, 1),
                "baseline_supply_c": settings.BASELINE_CHW_SUPPLY_C,
            },
        }
