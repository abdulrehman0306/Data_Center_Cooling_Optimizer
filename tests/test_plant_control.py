"""Interlocks, trips, takeover, limits and watchdog of the plant control.

Every test runs twice: with the Python copy of the rules and, if TwinCAT is
there, with the real PLC. The live plant model takes the place of the equipment.
"""

import math

import pytest

import settings
from control import plc_limits as limits
from control.closed_loop import ClosedLoop
from control.plc_rules import PlantControl

OFF, WAIT_FLOW, STARTING, RUNNING, STOPPING, TRIPPED = range(6)


@pytest.fixture(params=["python copy", pytest.param("twincat", marks=pytest.mark.twincat)])
def control(request):
    if request.param == "python copy":
        yield PlantControl()
        return
    link = pytest.importorskip("plc_link.plant_link", exc_type=(ImportError, OSError))
    plc = link.TwinCatControl()
    yield plc
    plc.close()


@pytest.fixture
def loop(control):
    """A plant that has just been switched on, in local mode."""
    return ClosedLoop(control)


@pytest.fixture
def running(loop):
    """A plant with chillers 1 and 2 running."""
    loop.run(60)
    assert loop.chillers_running() == [1, 2]
    return loop


def settle(loop):
    loop.run(900, step_s=5)


def follow_optimizer(loop, setpoint_c=10.0, chillers=2, free_cooling=False, tank_flow=0.0):
    loop.operator.bRemote = True
    loop.optimizer.fChwSetpointC = setpoint_c
    loop.optimizer.fInletSetpointC = 25.0
    loop.optimizer.nChillers = chillers
    loop.optimizer.bFreeCooling = free_cooling
    loop.optimizer.fTankFlowM3h = tank_flow


def alarm(loop, number):
    return loop.status.nAlarmState[number - 1]


# --- Interlocks ---------------------------------------------------------------


def test_chillers_start_only_after_both_flows_are_proven(loop):
    flow_time_s = {}

    def check(now):
        for i in range(3):
            if now.inputs.bChwFlow[i] and now.inputs.bCwFlow[i]:
                flow_time_s.setdefault(i, now.time_s)
            if now.outputs.bChillerRun[i]:
                assert now.time_s - flow_time_s[i] >= limits.FLOW_STABLE_S - 1

    loop.watchers.append(check)
    loop.run(60)
    assert loop.chillers_running() == [1, 2]


@pytest.mark.parametrize("pumps", ["chw_pump_fault", "cw_pump_fault"])
def test_chiller_never_starts_without_flow(loop, pumps):
    setattr(loop.plant, pumps, [True, True, True])
    loop.watchers.append(lambda now: check_no_chiller_command(now))
    loop.run(100)
    # After 60 s without flow the first one gives up.
    assert loop.status.nChillerTrip[0] == 5


def check_no_chiller_command(loop):
    assert not any(loop.outputs.bChillerRun)


def test_lost_condenser_flow_trips_the_chillers(running):
    running.plant.cw_pump_fault = [True, True, True]
    seconds = running.run_until(lambda now: now.status.nChillerState[0] == TRIPPED, 10)
    assert seconds <= limits.FLOW_LOST_S + 2
    assert list(running.status.nChillerTrip)[:2] == [4, 4]
    assert not any(running.outputs.bChillerRun)


def test_lost_chilled_water_flow_trips_the_chillers(running):
    running.plant.chw_pump_fault = [True, True, True]
    running.run(10)
    assert list(running.status.nChillerTrip)[:2] == [3, 3]


# --- Trips and takeover -------------------------------------------------------


def test_standby_chiller_takes_over_within_60_seconds(running):
    settle(running)
    running.plant.chiller_fault[0] = True
    running.highest_inlet_c = 0.0
    seconds = running.run_until(lambda now: now.chillers_running() == [2, 3], 60)
    assert seconds <= 60
    settle(running)
    assert running.highest_inlet_c < limits.INLET_ALARM_C
    assert running.plant.chw_supply_c == pytest.approx(10.0, abs=0.3)


def test_trip_stays_latched_until_reset(running):
    running.plant.chiller_fault[0] = True
    running.run(5)
    running.plant.chiller_fault[0] = False
    running.run(20)
    assert running.status.nChillerState[0] == TRIPPED

    running.operator.bReset = True
    running.run(2)
    assert running.status.nChillerState[0] == OFF
    # The reset alone does not start it, the standby chiller does the work.
    running.run(60)
    assert running.chillers_running() == [2, 3]


def test_reset_does_not_clear_a_fault_that_is_still_there(running):
    running.plant.chiller_fault[0] = True
    running.run(5)
    running.operator.bReset = True
    running.run(2)
    assert running.status.nChillerState[0] == TRIPPED


def test_chiller_without_run_feedback_trips(loop):
    loop.plant.chiller_no_feedback[0] = True
    loop.run_until(lambda now: now.outputs.bChillerRun[0], 60)
    seconds = loop.run_until(lambda now: now.status.nChillerTrip[0] == 2, 60)
    assert seconds == pytest.approx(limits.CHILLER_FEEDBACK_S, abs=1)
    loop.run(60)
    assert loop.chillers_running() == [2, 3]


@pytest.mark.parametrize("fault", ["chw_pump_fault", "cw_pump_fault",
                                   "chw_pump_no_feedback", "cw_pump_no_feedback"])
def test_standby_pump_takes_over_and_the_chillers_keep_running(running, fault):
    getattr(running.plant, fault)[0] = True
    running.run(20)
    pumps = running.outputs.bChwPumpRun if "chw" in fault else running.outputs.bCwPumpRun
    assert list(pumps) == [False, True, True]
    assert running.chillers_running() == [1, 2]


def test_fan_trip_gives_an_alarm(running):
    running.plant.fan_fault = True
    running.run(3)
    assert running.status.nFanTrip == 1
    assert alarm(running, 10) == 1


def test_missing_standby_gives_an_alarm(running):
    running.plant.chiller_fault = [True, True, False]
    running.run(60)
    assert running.chillers_running() == [3]
    assert alarm(running, 15) == 1


def test_operator_stop_works_at_once(running):
    running.operator.bEnable = False
    running.run(1)
    assert not any(running.outputs.bChillerRun)
    # The water flows a bit longer than the chillers run.
    assert any(running.outputs.bChwPumpRun)
    running.run(120)
    assert not any(running.outputs.bChwPumpRun)
    assert not any(running.outputs.bCwPumpRun)
    assert not running.outputs.bFanRun


# --- Shortest run and off times -----------------------------------------------


# The setpoint of 13 C fits to the water just after the start. With colder
# setpoints the PLC would rightly keep the second chiller as help.


def test_shortest_run_time(running):
    follow_optimizer(running, setpoint_c=13.0, chillers=1)
    running.run(600, step_s=5)
    assert running.chillers_running() == [1, 2]
    running.run(330, step_s=5)
    assert running.chillers_running() == [1]


def test_shortest_off_time(running):
    running.plant.chiller_fault[2] = True       # no standby
    follow_optimizer(running, setpoint_c=13.0, chillers=1)
    running.run_until(lambda now: now.status.nChillerState[1] == OFF, 1200, step_s=5)
    running.optimizer.nChillers = 2
    seconds = running.run_until(lambda now: now.outputs.bChillerRun[1], 900, step_s=5)
    assert seconds >= limits.MIN_OFF_S


# --- Setpoints from Python ----------------------------------------------------


@pytest.mark.parametrize("sent, used", [(2.0, 8.0), (12.0, 12.0), (30.0, 16.0)])
def test_water_setpoint_is_limited(loop, sent, used):
    follow_optimizer(loop, setpoint_c=sent)
    loop.run(2)
    assert loop.status.nMode == 2
    loop.run(1800, step_s=5)    # the ramp waits for the water, so it needs some time
    assert loop.outputs.fChwSetpointC == pytest.approx(used)
    assert loop.status.bSetpointLimited == (sent != used)


def test_tank_flow_and_chiller_number_are_limited(loop):
    follow_optimizer(loop, chillers=7, tank_flow=500.0)
    loop.run(620, step_s=5)
    assert loop.outputs.fTankFlowM3h == pytest.approx(60.0)
    assert loop.status.nChillersNeeded == 2


def test_setpoints_change_as_a_ramp(running):
    follow_optimizer(running, setpoint_c=14.0, tank_flow=60.0)
    running.run(60)
    assert running.outputs.fChwSetpointC == pytest.approx(10.0 + limits.SETPOINT_RAMP_K_PER_MIN)
    assert running.outputs.fTankFlowM3h == pytest.approx(limits.TANK_RAMP_M3H_PER_MIN)


def test_start_of_tank_charging_does_not_warm_the_servers(running):
    follow_optimizer(running, setpoint_c=8.0)
    running.run(5400, step_s=5)
    running.highest_inlet_c = 0.0
    follow_optimizer(running, setpoint_c=13.0, tank_flow=60.0)
    running.run(1800, step_s=5)
    assert running.highest_inlet_c < limits.INLET_WARNING_C


def test_chiller_stops_only_when_the_tank_flow_is_reached(running):
    running.plant.tank.cold_m3 = 120.0
    follow_optimizer(running, setpoint_c=13.0, tank_flow=30.0)
    running.run(3600, step_s=5)
    running.highest_inlet_c = 0.0
    follow_optimizer(running, setpoint_c=8.0, chillers=1, tank_flow=-30.0)

    def check(now):
        if now.outputs.fTankFlowM3h > -29.9:
            assert len(now.chillers_running()) == 2
        assert now.status.nHelp == 0        # the plan works, no extra chiller

    running.watchers.append(check)
    running.run(3600, step_s=5)
    assert len(running.chillers_running()) == 1
    assert running.highest_inlet_c < 26.0


def test_setpoint_waits_for_the_water(running):
    follow_optimizer(running, setpoint_c=14.0)
    running.run(2400, step_s=5)
    follow_optimizer(running, setpoint_c=8.0, chillers=1, tank_flow=0.0)
    running.watchers.append(lambda now: check_setpoint_is_near(now))
    running.run(1200, step_s=5)


def check_setpoint_is_near(loop):
    assert loop.plant.chw_supply_c < loop.outputs.fChwSetpointC + limits.SETPOINT_HOLD_K + 0.2


def test_empty_tank_is_not_discharged(loop):
    loop.plant.tank.cold_m3 = 8.0       # 4 %
    follow_optimizer(loop, tank_flow=-30.0)
    loop.run(2)
    assert loop.outputs.fTankFlowM3h == 0.0


def test_invalid_number_is_refused(loop):
    follow_optimizer(loop, setpoint_c=math.nan)
    loop.run(2)
    assert loop.status.nMode == 1
    assert loop.outputs.fChwSetpointC == limits.CHW_SETPOINT_SAFE_C


def test_one_chiller_runs_even_if_the_optimizer_asks_for_none(running):
    follow_optimizer(running, chillers=0)
    running.run(5)
    assert running.status.nChillersNeeded == 1


# --- Watchdog -----------------------------------------------------------------


def test_watchdog_falls_back_to_safe_setpoints(running):
    follow_optimizer(running, setpoint_c=14.0, tank_flow=20.0)
    running.run(500, step_s=5)
    assert running.outputs.fChwSetpointC == pytest.approx(14.0)

    running.optimizer_alive = False
    seconds = running.run_until(lambda now: now.status.nMode == 1, 70)
    assert seconds == pytest.approx(limits.HEARTBEAT_TIMEOUT_S, abs=1)
    assert running.outputs.fChwSetpointC == limits.CHW_SETPOINT_SAFE_C
    assert running.outputs.fTankFlowM3h == 0.0
    assert alarm(running, 13) == 1

    running.optimizer_alive = True
    running.run(2)
    assert running.status.nMode == 2


# --- Free cooling -------------------------------------------------------------


def test_change_to_free_cooling_and_back(control):
    loop = ClosedLoop(control, wet_bulb_c=-5.0)
    loop.run(60)
    settle(loop)
    follow_optimizer(loop, chillers=0, free_cooling=True)

    def check_valve(now):
        if now.outputs.bFreeCoolingValve:
            assert now.inputs.fTowerWaterC < now.inputs.fChwReturnC

    loop.watchers.append(check_valve)
    loop.run_until(lambda now: now.outputs.bFreeCoolingValve, 900, step_s=5)
    loop.run_until(lambda now: list(now.status.nChillerState) == [OFF] * 3, 1200, step_s=5)

    # The tower basin is slow, so the water may get colder than needed for a
    # while. It must not get too warm, and no chiller may have to start again.
    def check_stable(now):
        assert now.plant.chw_supply_c < 10.5
        assert now.plant.server_inlet_c < limits.INLET_WARNING_C
        assert list(now.status.nChillerState) == [OFF] * 3

    loop.watchers.append(check_stable)
    loop.run(3600, step_s=5)
    loop.watchers.remove(check_stable)
    assert loop.plant.chw_supply_c == pytest.approx(10.0, abs=0.5)

    # The chillers take over before the free cooling valve closes.
    loop.optimizer.bFreeCooling = False
    loop.optimizer.nChillers = 2
    loop.run_until(lambda now: not now.outputs.bFreeCoolingValve, 300)
    assert len(loop.chillers_running()) == 2


def test_plc_adds_chillers_when_free_cooling_is_too_weak(control):
    loop = ClosedLoop(control, wet_bulb_c=-5.0)
    loop.run(60)
    follow_optimizer(loop, chillers=0, free_cooling=True)
    loop.run_until(lambda now: list(now.status.nChillerState) == [OFF] * 3, 2400, step_s=5)
    loop.plant.wet_bulb_c = 12.0        # the weather gets warm, the plan stays wrong
    loop.run(1800, step_s=5)
    assert loop.status.nHelp >= 1
    assert len(loop.chillers_running()) >= 1
    assert loop.highest_inlet_c < limits.INLET_ALARM_C


# --- Mixing valve for the condenser water -------------------------------------


@pytest.fixture
def cold_tower(control):
    """Free cooling and one chiller. The tower water is too cold for the chiller."""
    loop = ClosedLoop(control, wet_bulb_c=7.0)
    loop.run(1200, step_s=5)
    follow_optimizer(loop, setpoint_c=12.0, chillers=1, free_cooling=True)
    return loop


def test_mixing_valve_stays_closed_when_the_water_is_warm_enough(running):
    running.watchers.append(lambda now: check_mixing_valve_closed(now))
    settle(running)
    assert running.plant.condenser_in_c > limits.CONDENSER_SETPOINT_C


def check_mixing_valve_closed(loop):
    assert loop.outputs.fMixingValve == 0.0


def test_mixing_valve_opens_and_holds_the_condenser_water(cold_tower):
    cold_tower.run(3600, step_s=5)
    assert cold_tower.plant.tower_side_c < limits.CONDENSER_MIN_C
    assert cold_tower.outputs.fMixingValve > 20.0
    assert cold_tower.plant.condenser_in_c == pytest.approx(limits.CONDENSER_SETPOINT_C, abs=0.1)
    assert alarm(cold_tower, 16) == 0
    assert len(cold_tower.chillers_running()) == 1


def test_mixing_valve_closes_when_no_chiller_runs(control):
    loop = ClosedLoop(control, wet_bulb_c=-5.0)
    loop.run(1200, step_s=5)
    follow_optimizer(loop, setpoint_c=12.0, chillers=0, free_cooling=True)
    loop.run(3600, step_s=5)
    assert list(loop.status.nChillerState) == [OFF] * 3
    assert loop.plant.condenser_in_c < limits.CONDENSER_MIN_C
    assert loop.outputs.fMixingValve == 0.0
    assert alarm(loop, 16) == 0         # cold water is no problem without a chiller


def test_chiller_starts_with_cold_water_without_an_alarm(control):
    loop = ClosedLoop(control, wet_bulb_c=-10.0)
    loop.run(1200, step_s=5)
    follow_optimizer(loop, setpoint_c=12.0, chillers=0, free_cooling=True)
    loop.run(3600, step_s=5)
    loop.optimizer.nChillers = 2
    loop.watchers.append(lambda now: check_no_cold_water_alarm(now))
    loop.run(1800, step_s=5)
    assert len(loop.chillers_running()) == 2
    assert loop.plant.condenser_in_c == pytest.approx(limits.CONDENSER_SETPOINT_C, abs=0.2)


def check_no_cold_water_alarm(loop):
    assert alarm(loop, 16) == 0


def test_too_cold_condenser_water_gives_an_alarm_and_then_a_trip(running):
    # A wrong sensor, so that the water stays "cold" whatever the PLC does.
    running.plant.condenser_sensor_error_k = limits.CONDENSER_MIN_C - 0.1 - running.plant.condenser_in_c
    running.watchers.append(lambda now: hold_measured_value(now, limits.CONDENSER_MIN_C - 0.1))
    running.run_until(lambda now: alarm(now, 16) == 1, 400)
    alarm_s = running.time_s - 60
    running.run_until(lambda now: now.status.nChillerState[0] == TRIPPED, 700)
    trip_s = running.time_s - 60
    assert alarm_s == pytest.approx(limits.CONDENSER_ALARM_S, abs=2)
    assert trip_s == pytest.approx(limits.CONDENSER_TRIP_S, abs=2)
    assert list(running.status.nChillerTrip)[:2] == [6, 6]
    assert not any(running.outputs.bChillerRun)


def hold_measured_value(loop, value_c):
    loop.plant.condenser_sensor_error_k = value_c - loop.plant.condenser_in_c


def test_condenser_water_just_above_the_minimum_is_allowed(running):
    running.watchers.append(lambda now: hold_measured_value(now, limits.CONDENSER_MIN_C + 0.1))
    running.run(900)
    assert alarm(running, 16) == 0
    assert running.chillers_running() == [1, 2]


@pytest.mark.parametrize("wet_bulb_c", [5.0, 7.0, 10.0])
def test_stuck_mixing_valve_stops_free_cooling_before_a_chiller_trips(control, wet_bulb_c):
    loop = ClosedLoop(control, wet_bulb_c=wet_bulb_c)
    loop.run(1200, step_s=5)
    loop.plant.mixing_valve_stuck = True            # it stays closed
    follow_optimizer(loop, setpoint_c=12.0, chillers=1, free_cooling=True)
    loop.watchers.append(lambda now: check_no_trip(now))
    loop.run_until(lambda now: alarm(now, 16) == 1, 3600)
    loop.run(7200, step_s=5)
    assert loop.status.bFreeCoolingBlocked
    assert not loop.outputs.bFreeCoolingValve
    assert loop.plant.condenser_in_c > limits.CONDENSER_MIN_C
    assert loop.highest_inlet_c < limits.INLET_WARNING_C

    # After the repair and the reset, free cooling comes back.
    loop.plant.mixing_valve_stuck = False
    loop.operator.bReset = True
    loop.run(3600, step_s=5)
    assert loop.outputs.bFreeCoolingValve
    assert not loop.status.bFreeCoolingBlocked


def check_no_trip(loop):
    assert max(loop.status.nChillerTrip) == 0


@pytest.mark.parametrize("wet_bulb_c", [-12.0, -5.0])
def test_stuck_mixing_valve_in_frost_does_not_warm_the_servers(control, wet_bulb_c):
    # The water warms up too slowly here, so chillers do trip. The rest must hold the hall.
    loop = ClosedLoop(control, wet_bulb_c=wet_bulb_c)
    loop.run(1200, step_s=5)
    loop.plant.mixing_valve_stuck = True
    follow_optimizer(loop, setpoint_c=12.0, chillers=2, free_cooling=True)
    loop.run(10800, step_s=5)
    assert 6 in list(loop.status.nChillerTrip)
    assert len(loop.chillers_running()) >= 1
    assert loop.highest_inlet_c < limits.INLET_WARNING_C
    assert loop.plant.server_inlet_c == pytest.approx(25.0, abs=0.1)


@pytest.mark.parametrize("optimizer_alive", [True, False])
def test_free_cooling_is_the_last_source_when_all_chillers_have_tripped(control, optimizer_alive):
    loop = ClosedLoop(control, wet_bulb_c=-5.0)
    loop.run(1200, step_s=5)
    follow_optimizer(loop, setpoint_c=12.0, chillers=1, free_cooling=True)
    loop.plant.mixing_valve_stuck = True
    loop.run_until(lambda now: now.status.bFreeCoolingBlocked, 3600)
    loop.plant.chiller_fault = [True] * 3
    loop.run_until(lambda now: list(now.status.nChillerState) == [TRIPPED] * 3, 600)
    loop.optimizer_alive = optimizer_alive
    loop.run(7200, step_s=5)
    assert loop.outputs.bFreeCoolingValve
    assert loop.highest_inlet_c < settings.SERVER_INLET_LIMIT_C
    assert loop.plant.server_inlet_c == pytest.approx(25.0, abs=0.1)


# --- Server inlet setpoint ----------------------------------------------------


@pytest.mark.parametrize("sent, used", [(20.0, 24.0), (24.5, 24.5), (30.0, 26.0)])
def test_server_inlet_setpoint_is_limited_and_held(running, sent, used):
    # With 12 C water the pumps have room in both directions.
    follow_optimizer(running, setpoint_c=12.0)
    running.optimizer.fInletSetpointC = sent
    running.run(3600, step_s=5)
    assert running.outputs.fInletSetpointC == pytest.approx(used)
    assert running.status.bSetpointLimited == (sent != used)
    assert running.plant.server_inlet_c == pytest.approx(used, abs=0.1)


def test_server_inlet_setpoint_changes_as_a_ramp(running):
    follow_optimizer(running)
    running.optimizer.fInletSetpointC = 26.0
    running.run(60)
    assert running.outputs.fInletSetpointC == pytest.approx(25.0 + limits.INLET_RAMP_K_PER_MIN)


def test_server_inlet_setpoint_goes_back_to_the_safe_value(running):
    follow_optimizer(running)
    running.optimizer.fInletSetpointC = 26.0
    running.run(600, step_s=5)
    running.optimizer_alive = False
    running.run(70)
    assert running.status.nMode == 1
    assert running.outputs.fInletSetpointC == limits.INLET_SETPOINT_SAFE_C


def test_invalid_server_inlet_setpoint_is_refused(loop):
    follow_optimizer(loop)
    loop.optimizer.fInletSetpointC = math.nan
    loop.run(2)
    assert loop.status.nMode == 1
    assert loop.outputs.fInletSetpointC == limits.INLET_SETPOINT_SAFE_C


# --- Alarms -------------------------------------------------------------------


def test_alarm_goes_through_all_states(running):
    running.plant.chiller_fault[0] = True
    running.run(2)
    assert alarm(running, 1) == 1       # active
    running.operator.bAcknowledge = True
    running.run(1)
    assert alarm(running, 1) == 2       # active, acknowledged
    running.plant.chiller_fault[0] = False
    running.operator.bReset = True
    running.run(2)
    assert alarm(running, 1) == 0       # over and seen


def test_alarm_that_is_over_stays_until_acknowledged(running):
    running.plant.chiller_fault[0] = True
    running.run(2)
    running.plant.chiller_fault[0] = False
    running.operator.bReset = True
    running.run(2)
    assert alarm(running, 1) == 3
    running.operator.bAcknowledge = True
    running.run(1)
    assert alarm(running, 1) == 0
