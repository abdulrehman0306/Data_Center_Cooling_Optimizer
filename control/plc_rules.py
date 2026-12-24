"""Python copy of the plant control in the PLC.

The PLC program in TwinCAT is the original. This copy exists because a full year
would take too long on the PLC and because GitHub cannot run TwinCAT. Each class
has the same name (without FB_) and the same steps as its function block, so the
two can be read side by side. The reasons for the rules are explained there.
"""

from control import plc_limits as limits
from plc_link.plant_types import (
    ChillerState, ChillerTripCause, PlantOutputs, PlantStatus, PumpTripCause)

UNITS = range(limits.UNITS_INSTALLED)


def limit(low, value, high):
    return max(low, min(value, high))


class ProcessTimer:
    """On-delay timer that counts process seconds."""

    def __init__(self):
        self.elapsed_s = 0.0
        self.done = False

    def step(self, running, set_s, step_s):
        self.elapsed_s = self.elapsed_s + step_s if running else 0.0
        self.done = running and self.elapsed_s >= set_s
        return self.done


class RisingEdge:
    def __init__(self):
        self.last = False

    def step(self, signal):
        rising = signal and not self.last
        self.last = signal
        return rising


class Pump:
    """FB_Pump, also used for the tower fan."""

    def __init__(self):
        self.start_edge = RisingEdge()
        self.reset_edge = RisingEdge()
        self.feedback_timer = ProcessTimer()
        self.run_command = False
        self.running = False
        self.trip_cause = PumpTripCause.NONE

    @property
    def tripped(self):
        return self.trip_cause != PumpTripCause.NONE

    def step(self, start, reset, feedback, healthy, step_s):
        start_now = self.start_edge.step(start)
        reset_now = self.reset_edge.step(reset)
        no_feedback = self.feedback_timer.step(
            self.run_command and not feedback, limits.PUMP_FEEDBACK_S, step_s)

        if reset_now:
            self.trip_cause = PumpTripCause.NONE
        if self.trip_cause == PumpTripCause.NONE:
            if not healthy:
                self.trip_cause = PumpTripCause.DRIVE_FAULT
            elif no_feedback:
                self.trip_cause = PumpTripCause.NO_RUN_FEEDBACK

        if not start or self.tripped:
            self.run_command = False
        elif start_now:
            self.run_command = True
        self.running = self.run_command and feedback


class DutySelector:
    """FB_DutySelector: chooses which of three equal units run."""

    def __init__(self):
        self.selected = [False] * 3
        self.missing = 0

    def step(self, needed, available, running):
        for i in UNITS:
            if not available[i]:
                self.selected[i] = False
        for i in reversed(UNITS):
            if self.selected[i] and sum(self.selected) > needed:
                self.selected[i] = False
        for i in UNITS:
            if available[i] and running[i] and sum(self.selected) < needed:
                self.selected[i] = True
        for i in UNITS:
            if available[i] and sum(self.selected) < needed:
                self.selected[i] = True
        self.missing = needed - sum(self.selected)


class Chiller:
    """FB_Chiller: start and stop sequence with interlocks."""

    def __init__(self):
        self.reset_edge = RisingEdge()
        self.flow_stable = ProcessTimer()
        self.flow_start = ProcessTimer()
        self.feedback_timer = ProcessTimer()
        self.chw_lost = ProcessTimer()
        self.cw_lost = ProcessTimer()
        self.condenser_cold = ProcessTimer()
        self.after_run = ProcessTimer()
        self.run_s = 0.0
        self.off_s = limits.MIN_OFF_S
        self.state = ChillerState.OFF
        self.trip_cause = ChillerTripCause.NONE
        self.run_command = False
        self.valve_open = False
        self.running = False
        self.available = True
        self.run_seconds_total = 0.0

    def step(self, request, stop_now, reset, healthy, feedback, chw_flow, cw_flow,
             condenser_too_cold, step_s):
        reset_now = self.reset_edge.step(reset)
        waiting = self.state == ChillerState.WAIT_FLOW
        flow_ok = self.flow_stable.step(waiting and chw_flow and cw_flow, limits.FLOW_STABLE_S, step_s)
        flow_late = self.flow_start.step(waiting, limits.FLOW_START_TIMEOUT_S, step_s)
        no_feedback = self.feedback_timer.step(
            self.run_command and not feedback, limits.CHILLER_FEEDBACK_S, step_s)
        chw_lost = self.chw_lost.step(self.run_command and not chw_flow, limits.FLOW_LOST_S, step_s)
        cw_lost = self.cw_lost.step(self.run_command and not cw_flow, limits.FLOW_LOST_S, step_s)
        condenser_cold = self.condenser_cold.step(
            self.run_command and condenser_too_cold, limits.CONDENSER_TRIP_S, step_s)
        after_run_over = self.after_run.step(
            self.state == ChillerState.STOPPING and not feedback, limits.CHILLER_AFTER_RUN_S, step_s)

        if self.state in (ChillerState.OFF, ChillerState.TRIPPED):
            self.off_s += step_s
        if self.state == ChillerState.RUNNING:
            self.run_s += step_s

        if self.state == ChillerState.TRIPPED and reset_now:
            self.state = ChillerState.OFF
            self.trip_cause = ChillerTripCause.NONE

        new_trip = ChillerTripCause.NONE
        if not healthy:
            new_trip = ChillerTripCause.CHILLER_FAULT
        elif no_feedback:
            new_trip = ChillerTripCause.NO_RUN_FEEDBACK
        elif chw_lost:
            new_trip = ChillerTripCause.CHW_FLOW_LOST
        elif cw_lost:
            new_trip = ChillerTripCause.CW_FLOW_LOST
        elif condenser_cold:
            new_trip = ChillerTripCause.CONDENSER_TOO_COLD
        elif flow_late and not flow_ok:
            new_trip = ChillerTripCause.NO_FLOW_AT_START
        if new_trip != ChillerTripCause.NONE and self.state != ChillerState.TRIPPED:
            if self.state not in (ChillerState.OFF, ChillerState.WAIT_FLOW):
                self.off_s = 0.0
            self.state = ChillerState.TRIPPED
            self.trip_cause = new_trip

        if self.state == ChillerState.OFF:
            if request and not stop_now and self.off_s >= limits.MIN_OFF_S:
                self.state = ChillerState.WAIT_FLOW
        elif self.state == ChillerState.WAIT_FLOW:
            if not request or stop_now:
                self.state = ChillerState.OFF
            elif flow_ok:
                self.state = ChillerState.STARTING
        elif self.state == ChillerState.STARTING:
            if stop_now:
                self.state = ChillerState.STOPPING
            elif feedback:
                self.state = ChillerState.RUNNING
                self.run_s = 0.0
        elif self.state == ChillerState.RUNNING:
            if stop_now or (not request and self.run_s >= limits.MIN_RUN_S):
                self.state = ChillerState.STOPPING
        elif self.state == ChillerState.STOPPING:
            if after_run_over:
                self.state = ChillerState.OFF
                self.off_s = 0.0

        self.run_command = self.state in (ChillerState.STARTING, ChillerState.RUNNING)
        self.valve_open = self.state not in (ChillerState.OFF, ChillerState.TRIPPED)
        self.running = self.state == ChillerState.RUNNING and feedback
        self.available = (
            self.state == ChillerState.WAIT_FLOW or self.run_command
            or (self.state == ChillerState.OFF and self.off_s >= limits.MIN_OFF_S)
        )
        if self.running:
            self.run_seconds_total += step_s


class Alarm:
    """FB_Alarm: 0 normal, 1 active, 2 acknowledged, 3 over but not acknowledged."""

    def __init__(self):
        self.delay = ProcessTimer()
        self.state = 0

    def step(self, condition, acknowledge, delay_s, step_s):
        active = self.delay.step(condition, delay_s, step_s)
        if self.state == 0:
            if active:
                self.state = 1
        elif self.state == 1:
            if acknowledge:
                self.state = 2 if active else 0
            elif not active:
                self.state = 3
        elif self.state == 2:
            if not active:
                self.state = 0
        elif self.state == 3:
            if active:
                self.state = 1
            elif acknowledge:
                self.state = 0


class PI:
    """FB_PI: controller for a drive speed or a valve position in percent."""

    def __init__(self):
        self.integral = 0.0
        self.out = 0.0

    def step(self, auto, manual, error, gain, integral_time_s, low, step_s, high=100.0):
        if auto:
            self.integral = limit(low, self.integral + gain * error * step_s / integral_time_s, high)
            self.out = limit(low, self.integral + gain * error, high)
        else:
            self.out = manual
            self.integral = limit(low, manual, high)


class Setpoints:
    """FB_Setpoints: watchdog and limits for the values of the optimizer."""

    def __init__(self):
        self.last_heartbeat = 0
        self.silent_s = limits.HEARTBEAT_TIMEOUT_S
        self.link_ok = False
        self.mode = 0
        self.limited = False
        self.chw_setpoint_c = limits.CHW_SETPOINT_SAFE_C
        self.inlet_setpoint_c = limits.INLET_SETPOINT_SAFE_C
        self.tank_flow = 0.0
        self.chillers = 0
        self.free_cooling = False

    def step(self, optimizer, enable, remote, tank_cold_percent, chw_supply_c, step_s):
        if optimizer.nHeartbeat != self.last_heartbeat:
            self.silent_s = 0.0
        else:
            self.silent_s += step_s
        self.last_heartbeat = optimizer.nHeartbeat
        self.link_ok = self.silent_s < limits.HEARTBEAT_TIMEOUT_S

        valid = (optimizer.fChwSetpointC == optimizer.fChwSetpointC
                 and optimizer.fInletSetpointC == optimizer.fInletSetpointC
                 and optimizer.fTankFlowM3h == optimizer.fTankFlowM3h)
        if not enable:
            self.mode = 0
        elif remote and self.link_ok and valid:
            self.mode = 2
        else:
            self.mode = 1

        if self.mode == 2:
            target_c = limit(
                limits.CHW_SETPOINT_MIN_C, optimizer.fChwSetpointC, limits.CHW_SETPOINT_MAX_C)
            target_inlet_c = limit(
                limits.INLET_SETPOINT_MIN_C, optimizer.fInletSetpointC, limits.INLET_SETPOINT_MAX_C)
            target_flow = limit(
                -limits.TANK_FLOW_MAX_M3H, optimizer.fTankFlowM3h, limits.TANK_FLOW_MAX_M3H)
            requested = limit(0, optimizer.nChillers, limits.UNITS_ON_DUTY)
            self.free_cooling = optimizer.bFreeCooling
            self.limited = (
                target_c != optimizer.fChwSetpointC
                or target_inlet_c != optimizer.fInletSetpointC
                or target_flow != optimizer.fTankFlowM3h
                or requested != optimizer.nChillers
            )
            empty = tank_cold_percent <= limits.TANK_EMPTY_PERCENT
            full = tank_cold_percent >= limits.TANK_FULL_PERCENT
            if (target_flow < 0 and empty) or (target_flow > 0 and full):
                target_flow = 0.0
                self.tank_flow = 0.0

            change_c = limits.SETPOINT_RAMP_K_PER_MIN * step_s / 60.0
            change_inlet_c = limits.INLET_RAMP_K_PER_MIN * step_s / 60.0
            change_flow = limits.TANK_RAMP_M3H_PER_MIN * step_s / 60.0
            water_follows = chw_supply_c <= self.chw_setpoint_c + limits.SETPOINT_HOLD_K
            if target_c > self.chw_setpoint_c or water_follows:
                self.chw_setpoint_c += limit(-change_c, target_c - self.chw_setpoint_c, change_c)
            self.inlet_setpoint_c += limit(
                -change_inlet_c, target_inlet_c - self.inlet_setpoint_c, change_inlet_c)
            self.tank_flow += limit(-change_flow, target_flow - self.tank_flow, change_flow)

            # More chillers at once, fewer only when the tank flow is reached.
            if requested >= self.chillers or abs(target_flow - self.tank_flow) < 0.1:
                self.chillers = requested
        else:
            self.chw_setpoint_c = limits.CHW_SETPOINT_SAFE_C
            self.inlet_setpoint_c = limits.INLET_SETPOINT_SAFE_C
            self.tank_flow = 0.0
            self.chillers = limits.UNITS_ON_DUTY
            self.free_cooling = False
            self.limited = remote and self.link_ok and not valid


class Staging:
    """FB_Staging: number of chillers and free cooling valve."""

    def __init__(self):
        self.by_load = limits.UNITS_ON_DUTY
        self.needed = 0
        self.help = 0
        self.valve_open = False
        self.ready = False
        self.too_warm_timer = ProcessTimer()
        self.good_again_timer = ProcessTimer()

    def step(self, mode, requested, free_cooling, running, setpoint_c, inputs, step_s):
        rated = limits.CHILLER_RATED_KW
        if inputs.fCoolingLoadKw > limits.STAGE_UP_SHARE * rated * self.by_load:
            self.by_load += 1
        elif inputs.fCoolingLoadKw < limits.STAGE_DOWN_SHARE * rated * (self.by_load - 1):
            self.by_load -= 1
        self.by_load = limit(1, self.by_load, limits.UNITS_ON_DUTY)

        too_warm = (inputs.fChwSupplyC > setpoint_c + limits.SUPPLY_TOO_WARM_K
                    or inputs.fServerInletC > limits.INLET_WARNING_C)
        add_one = self.too_warm_timer.step(too_warm and mode == 2, limits.HELP_DELAY_S, step_s)
        good_again = self.good_again_timer.step(not too_warm, limits.HELP_RELEASE_S, step_s)
        if mode != 2 or good_again:
            self.help = 0
        elif add_one:
            self.help = min(self.help + 1, limits.UNITS_ON_DUTY)
            self.too_warm_timer.step(False, 0.0, 0.0)

        without_free_cooling = self.by_load
        if mode == 2 and not free_cooling:
            without_free_cooling = max(requested, 1) + self.help
        without_free_cooling = min(without_free_cooling, limits.UNITS_ON_DUTY)

        tower_c, return_c = inputs.fTowerWaterC, inputs.fChwReturnC
        if mode == 0 or tower_c >= return_c:
            self.valve_open = False
        elif free_cooling and tower_c < return_c - limits.FREE_COOLING_OPEN_K:
            self.valve_open = True
        elif not free_cooling and running >= without_free_cooling:
            self.valve_open = False

        if not free_cooling or not self.valve_open:
            self.ready = False
        elif tower_c < setpoint_c - limits.FREE_COOLING_READY_K:
            self.ready = True

        if mode == 0:
            self.needed = 0
        elif free_cooling and self.valve_open and (self.ready or requested > 0):
            self.needed = min(requested + self.help, limits.UNITS_ON_DUTY)
        else:
            self.needed = without_free_cooling


class PlantControl:
    """FB_PlantControl: the whole plant, called once for each step."""

    def __init__(self):
        self.setpoints = Setpoints()
        self.staging = Staging()
        self.chillers = [Chiller() for _ in UNITS]
        self.chw_pumps = [Pump() for _ in UNITS]
        self.cw_pumps = [Pump() for _ in UNITS]
        self.fan = Pump()
        self.chiller_selector = DutySelector()
        self.chw_pump_selector = DutySelector()
        self.cw_pump_selector = DutySelector()
        self.cw_after_run = ProcessTimer()
        self.cw_pumps_needed = 0
        self.pump_speed = PI()
        self.fan_speed = PI()
        self.mixing_valve = PI()
        self.too_cold = ProcessTimer()
        self.any_chiller_on = False
        self.free_cooling_blocked = False
        self.alarms = [Alarm() for _ in range(limits.ALARM_COUNT)]

    def step(self, inputs, optimizer, operator, step_s):
        """One control step. Returns (PlantOutputs, PlantStatus)."""
        sp = self.setpoints
        reset = operator.bReset

        # 1. Setpoints
        sp.step(optimizer, operator.bEnable, operator.bRemote, inputs.fTankColdPercent,
                inputs.fChwSupplyC, step_s)

        # Stop free cooling before all chillers trip because of too cold condenser water.
        if reset:
            self.free_cooling_blocked = False
        condenser_too_cold = inputs.fCondenserInC < limits.CONDENSER_MIN_C
        if self.too_cold.step(self.any_chiller_on and condenser_too_cold, limits.CONDENSER_ALARM_S, step_s):
            self.free_cooling_blocked = True
        all_tripped = all(c.state == ChillerState.TRIPPED for c in self.chillers)
        free_cooling = sp.free_cooling and not self.free_cooling_blocked or sp.mode > 0 and all_tripped

        # 2. Number of chillers
        running = [c.running for c in self.chillers]
        self.staging.step(sp.mode, sp.chillers, free_cooling, sum(running),
                          sp.chw_setpoint_c, inputs, step_s)

        # 3. Chillers
        self.chiller_selector.step(self.staging.needed, [c.available for c in self.chillers], running)
        for i, chiller in enumerate(self.chillers):
            chiller.step(self.chiller_selector.selected[i], not operator.bEnable, reset,
                         inputs.bChillerHealthy[i], inputs.bChillerFeedback[i],
                         inputs.bChwFlow[i], inputs.bCwFlow[i], condenser_too_cold, step_s)
        valves_open = sum(c.valve_open for c in self.chillers)
        self.any_chiller_on = any(c.run_command for c in self.chillers)

        # 4. Chilled water pumps
        chw_needed = limits.UNITS_ON_DUTY if operator.bEnable or valves_open > 0 else 0

        # 5. Condenser water pumps
        wanted = valves_open
        if self.staging.valve_open or free_cooling:
            wanted = limits.UNITS_ON_DUTY
        wanted = min(wanted, limits.UNITS_ON_DUTY)
        delay_over = self.cw_after_run.step(
            wanted < self.cw_pumps_needed, limits.CW_PUMP_AFTER_RUN_S, step_s)
        if wanted > self.cw_pumps_needed or delay_over:
            self.cw_pumps_needed = wanted

        for selector, pumps, needed, healthy, feedback in (
            (self.chw_pump_selector, self.chw_pumps, chw_needed,
             inputs.bChwPumpHealthy, inputs.bChwPumpFeedback),
            (self.cw_pump_selector, self.cw_pumps, self.cw_pumps_needed,
             inputs.bCwPumpHealthy, inputs.bCwPumpFeedback),
        ):
            selector.step(needed, [not p.tripped for p in pumps], [p.running for p in pumps])
            for i, pump in enumerate(pumps):
                pump.step(selector.selected[i], reset, feedback[i], healthy[i], step_s)

        # 6. Tower fan. A stop comes from missing water, a trip only blocks the start.
        any_cw_pump = any(p.running for p in self.cw_pumps)
        self.fan.step(any_cw_pump and not self.fan.tripped, reset,
                      inputs.bFanFeedback, inputs.bFanHealthy, step_s)

        # 7. Speeds
        self.pump_speed.step(
            chw_needed > 0, limits.PUMP_SPEED_MIN, inputs.fServerInletC - sp.inlet_setpoint_c,
            10.0, 120.0, max(limits.PUMP_SPEED_MIN, limits.PUMP_SPEED_PER_VALVE * valves_open), step_s)
        only_free_cooling = self.staging.valve_open and (self.staging.needed == 0 or all_tripped)
        fan_full = free_cooling and not only_free_cooling
        fan_slow = self.free_cooling_blocked and condenser_too_cold and not all_tripped
        if only_free_cooling:
            fan_error = inputs.fChwSupplyC - sp.chw_setpoint_c
        else:
            fan_error = inputs.fTowerWaterC - limits.TOWER_SETPOINT_C
        self.fan_speed.step(any_cw_pump and not fan_full and not fan_slow, 100.0 if fan_full else limits.FAN_SPEED_MIN,
                            fan_error, 15.0, 900.0, limits.FAN_SPEED_MIN, step_s)

        self.mixing_valve.step(
            self.any_chiller_on and any_cw_pump, 0.0, limits.CONDENSER_SETPOINT_C - inputs.fCondenserInC,
            10.0, 30.0, 0.0, step_s, high=limits.MIXING_VALVE_MAX)

        # 8. Alarms, in the order of the PLC list
        missing = (self.chiller_selector.missing, self.chw_pump_selector.missing, self.cw_pump_selector.missing)
        conditions = [c.state == ChillerState.TRIPPED for c in self.chillers]
        conditions += [p.tripped for p in self.chw_pumps]
        conditions += [p.tripped for p in self.cw_pumps]
        conditions += [
            self.fan.tripped,
            inputs.fServerInletC > limits.INLET_ALARM_C,
            operator.bEnable and inputs.fChwSupplyC > sp.chw_setpoint_c + limits.SUPPLY_TOO_WARM_K,
            operator.bRemote and not sp.link_ok,
            sp.limited,
            max(missing) > 0,
            self.free_cooling_blocked,
        ]
        delays_s = [0.0] * limits.ALARM_COUNT
        delays_s[10] = 10.0
        delays_s[11] = 300.0
        for alarm, condition, delay_s in zip(self.alarms, conditions, delays_s):
            alarm.step(condition, operator.bAcknowledge, delay_s, step_s)

        return self._outputs(), self._status()

    def hold(self):
        """Nothing to do in a pause, see TwinCatControl.hold."""

    def close(self):
        """Nothing to close, see TwinCatControl.close."""

    def _outputs(self):
        out = PlantOutputs()
        out.fChwSetpointC = self.setpoints.chw_setpoint_c
        out.fTankFlowM3h = self.setpoints.tank_flow
        out.fChwPumpSpeed = min(self.pump_speed.out + 0.5 * max(self.setpoints.tank_flow, 0.0), 100.0)
        out.fFanSpeed = self.fan_speed.out
        out.fMixingValve = self.mixing_valve.out
        out.fInletSetpointC = self.setpoints.inlet_setpoint_c
        out.bChillerRun[:] = [c.run_command for c in self.chillers]
        out.bChillerValve[:] = [c.valve_open for c in self.chillers]
        out.bChwPumpRun[:] = [p.run_command for p in self.chw_pumps]
        out.bCwPumpRun[:] = [p.run_command for p in self.cw_pumps]
        out.bFanRun = self.fan.run_command
        out.bFreeCoolingValve = self.staging.valve_open
        return out

    def _status(self):
        status = PlantStatus()
        status.fChillerRunHours[:] = [c.run_seconds_total / 3600.0 for c in self.chillers]
        status.nMode = self.setpoints.mode
        status.nChillersNeeded = self.staging.needed
        status.nHelp = self.staging.help
        status.nChillerState[:] = [c.state for c in self.chillers]
        status.nChillerTrip[:] = [c.trip_cause for c in self.chillers]
        status.nChwPumpTrip[:] = [p.trip_cause for p in self.chw_pumps]
        status.nCwPumpTrip[:] = [p.trip_cause for p in self.cw_pumps]
        status.nFanTrip = self.fan.trip_cause
        status.nAlarmState[:] = [a.state for a in self.alarms]
        status.bLinkOk = self.setpoints.link_ok
        status.bSetpointLimited = self.setpoints.limited
        status.bFreeCoolingBlocked = self.free_cooling_blocked
        return status
