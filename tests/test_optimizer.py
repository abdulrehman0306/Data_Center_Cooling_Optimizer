"""Tests of the planner, the forecast and the optimizer run."""

import numpy as np
import pytest

import settings
from control.optimizer_run import run_optimizer
from control.simple_rule import run_simple_rule
from control.year_run import run_baseline, summary, year_inputs
from optimizer import power_table
from optimizer.forecast import Forecast
from optimizer.planner import PERIOD_TIMES_H, PERIODS_H, Planner
from plant.plant import plant_step
from plant.tank import Tank


@pytest.fixture(scope="module")
def planner():
    return Planner()


@pytest.fixture(scope="module")
def table():
    return power_table.load_table()


@pytest.fixture(scope="module")
def april():
    """Two days with cold nights and mild afternoons."""
    return year_inputs().loc["2025-04-14":].iloc[:192]


def constant(value):
    return np.full(len(PERIODS_H), float(value))


def new_tank():
    return Tank(cold_m3=100.0, cold_c=11.0, warm_c=22.0)


def test_periods_cover_24_hours():
    assert PERIODS_H.sum() == pytest.approx(24)
    assert PERIODS_H[0] == 0.25


def test_table_gives_the_power_of_the_plant_model(table):
    # Halfway between two table points: 2.5 C wet-bulb. Mode 0 = only free cooling.
    power, _ = power_table.power_for_periods(table, constant(2.5), constant(1000), 11.0, 22.0)
    power = power[:, list(power_table.INLET_SETPOINTS_C).index(25.0)]
    supply = list(power_table.SUPPLY_TEMPS_C).index(14.0)
    no_flow = list(power_table.TANK_FLOWS_M3_PER_H).index(0.0)
    exact = plant_step(1000, 2.5, 14.0, 0, True)["cooling_power_kw"]
    assert power[0, supply, 0, no_flow] == pytest.approx(exact, rel=0.02)


def test_plan_never_allows_a_server_inlet_above_the_limit(planner):
    for wet_bulb in (-8, 0, 8, 16, 23):
        plan = planner.plan(constant(wet_bulb), constant(1040), new_tank(), 2, False, 10.0)
        for t in range(len(PERIODS_H)):
            r = plant_step(1040, wet_bulb, plan.supply_c[t], 2, bool(plan.free_cooling[t]))
            assert r["server_inlet_c"] <= settings.PLAN_INLET_LIMIT_C + 0.01


def test_cold_weather_needs_no_chiller(planner):
    plan = planner.plan(constant(-3), constant(1000), new_tank(), 0, True, 10.0)
    assert (plan.chillers == 0).all()
    assert (plan.free_cooling == 1).all()


def test_hot_weather_needs_two_chillers_at_rated_capacity(planner):
    # 1050 kW is more than the 816 kW of one chiller, and the tank is only for hours.
    plan = planner.plan(constant(23), constant(1000), new_tank(), 2, False, 10.0)
    assert plan.chillers.max() == 2
    assert not plan.free_cooling.any()


def test_plan_keeps_the_tank_inside_its_limits(planner):
    wet_bulb = 7 + 5 * np.sin((PERIOD_TIMES_H - 6) / 24 * 2 * np.pi)
    plan = planner.plan(wet_bulb, constant(1000), new_tank(), 1, True, 12.0)
    volume = settings.TANK_VOLUME_M3
    assert plan.tank_m3.min() >= settings.TANK_MIN_SHARE * volume - 0.01
    assert plan.tank_m3.max() <= settings.TANK_MAX_SHARE * volume + 0.01
    assert plan.tank_m3[-1] >= settings.TANK_END_SHARE * volume - 0.01
    # The level must follow from the flows.
    expected = 100 + np.cumsum(plan.tank_flow * PERIODS_H)
    assert plan.tank_m3 == pytest.approx(expected, abs=0.5)


def test_tank_is_used_when_the_day_changes_between_cold_and_mild(planner):
    # At -3 C there is free cooling to spare, at 9 C a chiller is needed.
    wet_bulb = 3 + 6 * np.sin((PERIOD_TIMES_H - 6) / 24 * 2 * np.pi)
    with_tank = planner.plan(wet_bulb, constant(1000), new_tank(), 1, True, 12.0)
    without = Planner(use_tank=False).plan(wet_bulb, constant(1000), new_tank(), 1, True, 12.0)
    assert (without.tank_flow == 0).all()
    assert with_tank.power_kw @ PERIODS_H < without.power_kw @ PERIODS_H


def test_perfect_forecast_is_the_measured_weather(april):
    wet_bulb, load = Forecast(april, with_error=False).at(0)
    assert wet_bulb[0] == april["wet_bulb_c"].iloc[0]
    assert load[1] == pytest.approx(april["it_load_kw"].iloc[1:3].mean(), rel=0.001)


def test_forecast_error_grows_with_the_time_ahead():
    inputs = year_inputs()
    real = Forecast(inputs, with_error=False)
    forecast = Forecast(inputs, with_error=True)
    errors = np.array([forecast.at(i)[0] - real.at(i)[0] for i in range(0, 34000, 12)])
    assert (errors[:, 0] == 0).all()        # the present is measured
    assert errors[:, 1].std() == pytest.approx(settings.FORECAST_ERROR_NOW_K, abs=0.1)
    assert errors[:, -1].std() == pytest.approx(settings.FORECAST_ERROR_24H_K, abs=0.1)


def test_optimizer_uses_less_energy_and_keeps_the_limits(april):
    baseline, _ = run_baseline(april)
    optimized = run_optimizer(april, forecast_error=True)
    assert summary(optimized)["cooling_mwh"] < summary(baseline)["cooling_mwh"]
    assert optimized["server_inlet_c"].max() < settings.SERVER_INLET_LIMIT_C
    assert optimized["missing_cooling_kw"].max() <= 0.5
    assert optimized["chw_supply_c"].between(8, 16).all()
    per_chiller = optimized["chiller_cooling_kw"] / optimized["chillers_on"].clip(lower=1)
    assert per_chiller.max() <= settings.CHILLER_RATED_KW * 1.02


def test_simple_rule_holds_the_limits_and_uses_free_cooling_with_a_chiller(april):
    simple = run_simple_rule(april, 12.0)
    assert simple["missing_cooling_kw"].max() <= 0.5
    assert simple["server_inlet_c"].max() <= settings.PLAN_INLET_LIMIT_C
    assert (simple["free_cooling_on"] & (simple["chillers_on"] == 1)).any()
