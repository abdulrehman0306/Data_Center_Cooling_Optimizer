"""Tests of the two goals of the optimizer: lowest cooling energy or lowest total energy."""

import numpy as np
import pytest

import settings
from control.optimizer_run import run_optimizer
from control.year_run import summary, year_inputs
from optimizer import power_table
from optimizer.planner import PERIODS_H, Planner
from plant.plant import plant_step
from plant.tank import Tank

MIDDLE = settings.SERVER_FAN_SENSITIVITY_PER_K["middle"]


def constant(value):
    return np.full(len(PERIODS_H), float(value))


def make_plan(planner, wet_bulb_c, chillers, free_cooling):
    tank = Tank(cold_m3=100.0, cold_c=11.0, warm_c=22.0)
    return planner.plan(constant(wet_bulb_c), constant(1000), tank, chillers, free_cooling, 12.0)


@pytest.fixture(scope="module")
def for_cooling():
    return Planner(goal="cooling", choose_inlet=True, fan_sensitivity=MIDDLE)


@pytest.fixture(scope="module")
def for_total():
    return Planner(goal="total", choose_inlet=True, fan_sensitivity=MIDDLE)


@pytest.mark.parametrize("wet_bulb, setpoint, supply, mode", [
    (-3.0, 24.0, 11.0, (0, True)), (9.0, 26.0, 13.0, (1, True)), (18.0, 25.5, 10.0, (2, False)),
    (9.0, 24.0, 15.0, (2, False)),      # here the water is too warm for the setpoint
])
def test_table_with_extra_server_power_agrees_with_the_plant(wet_bulb, setpoint, supply, mode):
    high = settings.SERVER_FAN_SENSITIVITY_PER_K["high"]
    cooling, extra = power_table.power_for_periods(
        power_table.load_table(), constant(wet_bulb), constant(1000), 11.0, 22.0, high)
    at = (0, list(power_table.INLET_SETPOINTS_C).index(setpoint), list(power_table.SUPPLY_TEMPS_C).index(supply),
          power_table.MODES.index(mode), list(power_table.TANK_FLOWS_M3_PER_H).index(0.0))
    exact = plant_step(1000, wet_bulb, supply, *mode, fan_sensitivity=high, inlet_setpoint_c=setpoint)
    assert cooling[at] == pytest.approx(exact["cooling_power_kw"], rel=0.01)
    assert extra[at] == pytest.approx(exact["server_fan_extra_kw"], abs=0.1)


def test_hall_holds_the_chosen_server_inlet():
    for setpoint in settings.PLAN_INLET_SETPOINTS_C:
        r = plant_step(1000, 5.0, 11.0, 1, True, fan_sensitivity=MIDDLE, inlet_setpoint_c=setpoint)
        assert r["server_inlet_c"] == pytest.approx(setpoint, abs=0.01)


def test_the_server_inlet_stays_fixed_when_the_plan_may_not_choose_it():
    for wet_bulb in (-5, 9, 20):
        plan = make_plan(Planner(), wet_bulb, 1, True)
        assert (plan.inlet_setpoint_c == settings.SERVER_INLET_SETPOINT_C).all()


def test_cold_weather_shows_the_difference_between_the_goals(for_cooling, for_total):
    # There is enough free cooling, so warm air only makes the server fans faster.
    assert make_plan(for_cooling, -3, 0, True).inlet_setpoint_c[4:] == pytest.approx(26.0)
    assert make_plan(for_total, -3, 0, True).inlet_setpoint_c[4:] == pytest.approx(24.0)


def test_in_mild_weather_both_goals_want_warm_air(for_cooling, for_total):
    # Warm air lets free cooling do more of the work, and a chiller costs more
    # than the server fans.
    assert make_plan(for_cooling, 9, 1, True).inlet_setpoint_c[4:] == pytest.approx(26.0)
    assert make_plan(for_total, 9, 1, True).inlet_setpoint_c[4:] == pytest.approx(26.0)


def test_unknown_goal_is_refused():
    with pytest.raises(ValueError):
        Planner(goal="lowest price")


@pytest.mark.parametrize("day", ["2025-01-13", "2025-04-14", "2025-07-01"])
def test_each_goal_is_better_at_its_own_number(day):
    # Two days without the tank. With it, one goal can end with more stored cold
    # water than the other, and this is worth more than the difference looked for.
    # The change-over costs of the plan are not energy, so a very small difference
    # in the wrong direction is possible.
    days = year_inputs().loc[day:].iloc[:192]
    result = {goal: run_optimizer(days, True, use_tank=False, fan_sensitivity=MIDDLE, goal=goal, choose_inlet=True)
              for goal in ("cooling", "total")}
    numbers = {goal: summary(year) for goal, year in result.items()}
    assert numbers["total"]["total_mwh"] <= numbers["cooling"]["total_mwh"] * 1.0005
    assert numbers["cooling"]["cooling_mwh"] <= numbers["total"]["cooling_mwh"] * 1.005
    for year in result.values():
        assert year["missing_cooling_kw"].max() <= 0.5
        assert year["server_inlet_c"].max() < settings.SERVER_INLET_LIMIT_C
        assert year["inlet_setpoint_c"].between(24, 26).all()
