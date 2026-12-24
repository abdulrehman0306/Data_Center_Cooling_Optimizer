"""Tests of the extra server power in warm air, alone and inside the plant."""

import pandas as pd
import pytest

import settings
from control.closed_loop import ClosedLoop
from control.plc_rules import PlantControl
from control.simple_rule import run_simple_rule
from control.year_run import run_baseline, summary, year_inputs
from plant.plant import other_loads_kw, plant_step
from plant.servers import server_fan_extra_kw

CASES = settings.SERVER_FAN_SENSITIVITY_PER_K
THRESHOLD_C = settings.SERVER_FAN_THRESHOLD_C


def test_the_cases_are_the_published_range():
    # 0.35 to 0.5 % per degree, and the value in the middle.
    assert CASES["low"] == 0.0035
    assert CASES["high"] == 0.0050
    assert CASES["middle"] == pytest.approx((CASES["low"] + CASES["high"]) / 2)


@pytest.mark.parametrize("sensitivity", CASES.values())
def test_no_extra_power_at_or_below_the_threshold(sensitivity):
    for inlet_c in (15.0, 20.0, 23.99, THRESHOLD_C):
        assert server_fan_extra_kw(1000, inlet_c, sensitivity) == 0.0


@pytest.mark.parametrize("sensitivity", CASES.values())
def test_extra_power_grows_in_a_straight_line(sensitivity):
    one = server_fan_extra_kw(1000, THRESHOLD_C + 1, sensitivity)
    assert one == pytest.approx(1000 * sensitivity)
    assert server_fan_extra_kw(1000, THRESHOLD_C + 3, sensitivity) == pytest.approx(3 * one)
    assert server_fan_extra_kw(500, THRESHOLD_C + 1, sensitivity) == pytest.approx(one / 2)


def test_extra_power_by_hand():
    # 1000 kW at 26 C with 0.5 % per degree: 2 K x 5 kW = 10 kW
    assert server_fan_extra_kw(1000, 26.0, 0.005) == pytest.approx(10.0)


def test_cold_servers_change_nothing_in_the_plant():
    # At 8 C supply water the inlet is below 24 C.
    without = plant_step(1000, 14.0, 8.0, 2, False)
    with_fans = plant_step(1000, 14.0, 8.0, 2, False, fan_sensitivity=CASES["high"])
    assert without["server_inlet_c"] < THRESHOLD_C
    assert with_fans == without


@pytest.mark.parametrize("wet_bulb, supply, chillers, free_cooling", [
    (2.0, 12.0, 1, True), (8.0, 14.0, 2, True), (14.0, 16.0, 2, False), (5.0, 17.0, 2, True),
])
def test_energy_balance_closes_with_the_extra_power(wet_bulb, supply, chillers, free_cooling):
    r = plant_step(1000, wet_bulb, supply, chillers, free_cooling, fan_sensitivity=CASES["high"])
    assert r["server_fan_extra_kw"] > 1.0
    # The extra power fits to the inlet temperature that it causes itself.
    expected = server_fan_extra_kw(1000, r["server_inlet_c"], CASES["high"])
    assert r["server_fan_extra_kw"] == pytest.approx(expected, abs=0.001)
    # All electric power of the hall and the chillers leaves through the tower.
    heat_in = 1000 + r["server_fan_extra_kw"] + settings.HALL_FAN_POWER_KW + r["chiller_power_kw"]
    assert r["rejected_kw"] == pytest.approx(heat_in, rel=0.0001)
    # The site total is the sum of its parts.
    it_kw = 1000 + r["server_fan_extra_kw"]
    assert r["total_power_kw"] == pytest.approx(it_kw + r["cooling_power_kw"] + other_loads_kw(it_kw))
    assert r["pue"] == pytest.approx(r["total_power_kw"] / it_kw)


def test_pue_can_fall_while_the_site_uses_more():
    # The point of this extension. The same cooling power and 10 kW more in the
    # servers: 1280 / 1000 = 1.28 becomes 1290.8 / 1010 = 1.278.
    from plant.plant import pue
    before, after = pue(1000, 200), pue(1010, 200)
    assert after < before
    assert after * 1010 > before * 1000


def test_yearly_sums_with_extra_power_by_hand():
    # Two hours: 1000 kW IT, 10 kW extra, 200 kW cooling, 8 % other loads.
    table = pd.DataFrame({name: [40.0, 40.0] for name in (
        "chiller_power_kw", "chw_pump_power_kw", "cw_pump_power_kw", "tower_fan_power_kw", "hall_fan_power_kw")})
    table["it_load_kw"] = 1000.0
    table["server_fan_extra_kw"] = 10.0
    table["cooling_power_kw"] = 200.0
    table["free_cooling_on"] = False
    table["server_inlet_c"] = 26.0
    table["missing_cooling_kw"] = 0.0
    result = summary(table, step_h=1.0)
    assert result["server_fan_extra_mwh"] == pytest.approx(0.02)
    assert result["it_mwh"] == pytest.approx(2.02)
    assert result["total_mwh"] == pytest.approx(2.02 * 1.08 + 0.4)
    assert result["yearly_pue"] == pytest.approx((2.02 * 1.08 + 0.4) / 2.02)


@pytest.mark.parametrize("run", [run_baseline, run_simple_rule])
def test_controls_hold_the_limits_with_the_extra_heat(run):
    # The first week of July, a hot one, and the highest sensitivity.
    july = year_inputs(step_h=1.0).loc["2025-07-01":].iloc[:168]
    extra = {"step_h": 1.0} if run is run_baseline else {}
    year = run(july, 12.0, fan_sensitivity=CASES["high"], **extra)
    year = year[0] if run is run_baseline else year
    assert year["missing_cooling_kw"].max() <= 0.5
    assert year["server_inlet_c"].max() <= settings.PLAN_INLET_LIMIT_C
    assert year["server_fan_extra_kw"].min() > 0


def test_live_plant_keeps_its_heat_balance_and_agrees_with_the_year_model():
    loop = ClosedLoop(PlantControl(), wet_bulb_c=10.0)
    loop.plant.fan_sensitivity = CASES["high"]
    start_kwh = loop.plant.stored_heat_kwh()
    heat_kwh = 0.0
    for _ in range(7200):
        loop.step()
        heat_kwh += (loop.plant.heat_in_kw() - loop.plant.tower_heat_kw) / 3600 + loop.plant.tank_gain_kwh
    assert loop.plant.stored_heat_kwh() - start_kwh == pytest.approx(heat_kwh, abs=0.001)
    steady = plant_step(1000, 10.0, 10.0, 2, False, fan_sensitivity=CASES["high"])
    assert steady["server_fan_extra_kw"] > 1.0
    assert loop.plant.server_fan_extra_kw == pytest.approx(steady["server_fan_extra_kw"], abs=0.3)
