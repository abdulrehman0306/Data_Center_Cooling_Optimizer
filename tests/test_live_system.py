"""Tests of the live system: optimizer, control and plant together."""

import time

import pytest

from control.plc_rules import PlantControl
from live.scenarios import run_scenario, warm_up
from live.system import LiveSystem, Pace
from optimizer.planner import Planner


@pytest.fixture(scope="module")
def planner():
    return Planner()


@pytest.fixture
def twincat():
    link = pytest.importorskip("plc_link.plant_link", exc_type=(ImportError, OSError))
    plc = link.TwinCatControl()
    yield plc
    plc.close()


def seconds_of(messages, text):
    """Time of the first message that contains the text."""
    return messages[messages["message"].str.contains(text, regex=False)]["time_s"].iloc[0]


def check_chiller_trip(summary, messages):
    fault_s = seconds_of(messages, "FAULT")
    after = messages[messages["time_s"] > fault_s]
    assert seconds_of(after, ": running") - fault_s <= 60
    assert summary["broken_limits"] == "none"
    assert summary["seconds_until_stable"] != "never"


def test_chiller_trip_with_the_python_copy(planner):
    summary, messages, _ = run_scenario("chiller_trip", PlantControl(), planner)
    check_chiller_trip(summary, messages)


@pytest.mark.twincat
def test_chiller_trip_is_the_same_on_twincat_and_the_copy(planner, twincat):
    summary, messages, _ = run_scenario("chiller_trip", twincat, planner)
    check_chiller_trip(summary, messages)
    copy_summary, copy_messages, _ = run_scenario("chiller_trip", PlantControl(), planner)
    assert messages.equals(copy_messages)
    assert summary == copy_summary


def test_a_scenario_gives_the_same_result_every_time(planner):
    first = run_scenario("pump_trip", PlantControl(), planner, hours=0.4)
    second = run_scenario("pump_trip", PlantControl(), planner, hours=0.4)
    assert first[0] == second[0]
    assert first[1].equals(second[1])
    assert first[2].equals(second[2])


def test_pump_trip_does_not_stop_a_chiller(planner):
    summary, messages, _ = run_scenario("pump_trip", PlantControl(), planner, hours=0.2)
    assert not messages["message"].str.contains("Chiller").any()
    assert summary["broken_limits"] == "none"


def test_plc_works_alone_while_the_optimizer_is_gone(planner):
    summary, messages, values = run_scenario("optimizer_stops", PlantControl(), planner)
    stop_s = seconds_of(messages, "FAULT")
    assert seconds_of(messages, "own safe setpoints") - stop_s == pytest.approx(60, abs=2)
    alone = values[(values["time_s"] > stop_s + 1800) & (values["time_s"] < 3600)]
    assert (alone["chw_setpoint_c"] == 10.0).all()
    assert alone["chw_supply_c"].between(9.5, 10.5).all()
    assert values["control_mode"].iloc[-1] == 2
    assert summary["broken_limits"] == "none"


def test_heatwave_day_keeps_the_limits_without_help_from_the_plc(planner):
    summary, messages, _ = run_scenario("heatwave", PlantControl(), planner)
    assert summary["broken_limits"] == "none"
    assert not messages["message"].str.contains("too weak").any()


def run_cold_night_for_total_energy(control):
    """The optimizer also chooses the server inlet temperature."""
    planner = Planner(goal="total", choose_inlet=True, fan_sensitivity=0.00425)
    system = LiveSystem(control, "2025-01-13 20:00", planner)
    system.loop.plant.fan_sensitivity = 0.00425
    for _ in range(3 * 720):
        system.step(5.0)
    return system.values()


def check_cold_night_for_total_energy(values):
    # In the cold there is enough free cooling, so 24 C saves server fan power.
    assert values["inlet_setpoint_c"] == pytest.approx(24.0)
    assert values["server_inlet_c"] == pytest.approx(24.0, abs=0.2)
    assert values["server_fan_extra_kw"] < 1.0
    assert values["control_mode"] == 2


def test_optimizer_sets_the_server_inlet_temperature():
    check_cold_night_for_total_energy(run_cold_night_for_total_energy(PlantControl()))


@pytest.mark.twincat
def test_optimizer_sets_the_server_inlet_temperature_on_twincat(twincat):
    values = run_cold_night_for_total_energy(twincat)
    check_cold_night_for_total_energy(values)
    copy = run_cold_night_for_total_energy(PlantControl())
    assert values == pytest.approx(copy, abs=1e-6)


def test_new_plan_every_15_minutes(planner):
    system = LiveSystem(PlantControl(), "2025-04-15 10:00", planner)
    warm_up(system, 1800)
    assert system.plan_made_at_s == 900
    system.step(5.0)
    assert system.plan_made_at_s == 1800


def test_speed():
    pace = Pace(speed=50)
    start = time.monotonic()
    for _ in range(25):
        pace.wait(1.0)
    assert time.monotonic() - start == pytest.approx(0.5, abs=0.15)


@pytest.mark.twincat
def test_plc_stands_still_during_a_pause(planner, twincat):
    system = LiveSystem(twincat, "2025-04-15 10:00", planner)
    warm_up(system, 1800)
    hours = list(system.loop.status.fChillerRunHours)
    for _ in range(8):          # longer than the 5 s after which it goes to live mode
        twincat.hold()
        time.sleep(1)
    system.step(1.0)
    after = list(system.loop.status.fChillerRunHours)
    assert max(b - a for a, b in zip(hours, after)) <= 1.01 / 3600
    assert system.loop.status.nMode == 2
