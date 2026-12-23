"""Tests of the baseline control and of the yearly sums."""

import pandas as pd
import pytest

import settings
from control.baseline import BaselineState, baseline_step, chillers_for_load, free_cooling_limits_c
from control.year_run import run_baseline, summary, year_inputs
from plant.plant import plant_step

LIMITS = (-2.0, 0.0)


def test_free_cooling_starts_only_below_the_fixed_temperature():
    state = BaselineState()
    assert not baseline_step(state, -1.0, 1000, LIMITS, 0.25).free_cooling_on
    cold = baseline_step(state, -2.5, 1000, LIMITS, 0.25)
    assert cold.free_cooling_on
    assert cold.chillers_on == 0


def test_free_cooling_does_not_switch_back_inside_the_gap():
    state = BaselineState(free_cooling_on=True, chillers_on=0, hours_since_change=5.0)
    assert baseline_step(state, -1.0, 1000, LIMITS, 0.25).free_cooling_on
    warm = baseline_step(state, 0.5, 1000, LIMITS, 0.25)
    assert not warm.free_cooling_on
    assert warm.chillers_on == 2


def test_mode_is_kept_for_the_shortest_time():
    state = BaselineState(free_cooling_on=True, chillers_on=0, hours_since_change=0.5)
    assert baseline_step(state, 10.0, 1000, LIMITS, 0.25).free_cooling_on


def test_chillers_are_staged_by_load():
    # 816 kW rated: next chiller above 734 kW, back to one below 653 kW.
    assert chillers_for_load(700, 1) == 1
    assert chillers_for_load(740, 1) == 2
    assert chillers_for_load(700, 2) == 2
    assert chillers_for_load(640, 2) == 1


def test_free_cooling_is_enough_in_the_worst_case():
    # Fog at the stop temperature and the highest load of the year.
    start_c, stop_c = free_cooling_limits_c(10.0, 1050)
    assert start_c == pytest.approx(stop_c - settings.FREE_COOLING_HYSTERESIS_K)
    assert plant_step(1050, stop_c, 10.0, 0, True)["missing_cooling_kw"] < 0.01


def test_january_run_keeps_the_limits():
    january = year_inputs(step_h=1.0).iloc[:744]
    year, _ = run_baseline(january, step_h=1.0)
    assert year["missing_cooling_kw"].max() < 0.02
    assert year["server_inlet_c"].max() < settings.SERVER_INLET_LIMIT_C


def test_yearly_sums_by_hand():
    # Two hours at 1000 kW IT and 200 kW cooling: 2 MWh and 0.4 MWh, PUE 1.28.
    columns = ["chiller_power_kw", "chw_pump_power_kw", "cw_pump_power_kw",
               "tower_fan_power_kw", "hall_fan_power_kw"]
    table = pd.DataFrame({name: [40.0, 40.0] for name in columns})
    table["it_load_kw"] = 1000.0
    table["cooling_power_kw"] = 200.0
    table["free_cooling_on"] = [True, False]
    table["server_inlet_c"] = 25.0
    table["missing_cooling_kw"] = 0.0
    result = summary(table, step_h=1.0)
    assert result["it_mwh"] == pytest.approx(2.0)
    assert result["cooling_mwh"] == pytest.approx(0.4)
    assert result["yearly_pue"] == pytest.approx(1.28)
    assert result["free_cooling_hours"] == 1
