"""Tests of the live plant and of the shared limits."""

import re
from pathlib import Path

import pytest

import settings
from control import plc_limits
from control.closed_loop import ClosedLoop
from control.plc_rules import PlantControl
from plant.plant import plant_step


def test_heat_balance_closes_while_everything_changes():
    loop = ClosedLoop(PlantControl(), wet_bulb_c=5.0)
    loop.operator.bRemote = True
    loop.optimizer.fTankFlowM3h = -40.0
    loop.plant.air_cooling_kw = 0.0     # warm coils, so that they store heat too
    start_kwh = loop.plant.stored_heat_kwh()
    heat_kwh = 0.0
    for second in range(1800):
        if second == 600:
            loop.plant.chiller_fault[0] = True
        if second == 1200:
            loop.optimizer.fTankFlowM3h = 40.0
        loop.step()
        heat_kwh += (loop.plant.heat_in_kw() - loop.plant.tower_heat_kw) / 3600 + loop.plant.tank_gain_kwh
    assert loop.plant.stored_heat_kwh() - start_kwh == pytest.approx(heat_kwh, abs=0.001)


def test_live_plant_settles_at_the_steady_state_of_the_year_model():
    loop = ClosedLoop(PlantControl(), wet_bulb_c=10.0)
    loop.run(7200)
    steady = plant_step(1000, 10.0, 10.0, 2, False)
    assert loop.plant.chiller_power_kw == pytest.approx(steady["chiller_power_kw"], rel=0.01)
    assert loop.plant.server_inlet_c == pytest.approx(steady["server_inlet_c"], abs=0.05)
    assert loop.plant.tower_heat_kw == pytest.approx(steady["rejected_kw"], rel=0.01)


def test_live_mixing_valve_settles_at_the_steady_state_of_the_year_model():
    loop = ClosedLoop(PlantControl(), wet_bulb_c=7.0)
    loop.operator.bRemote = True
    loop.optimizer.fChwSetpointC = 12.0
    loop.optimizer.nChillers = 1
    loop.optimizer.bFreeCooling = True
    loop.run(14400, step_s=5)
    steady = plant_step(1000, 7.0, 12.0, 1, True)
    assert loop.plant.mixing_share == pytest.approx(steady["mixing_share"], abs=0.01)
    assert loop.plant.condenser_in_c == pytest.approx(steady["condenser_in_c"], abs=0.05)
    assert loop.plant.free_cooling_kw == pytest.approx(steady["free_cooling_kw"], rel=0.01)
    assert loop.plant.chiller_power_kw == pytest.approx(steady["chiller_power_kw"], rel=0.01)


def test_heat_balance_closes_with_the_mixing_valve():
    loop = ClosedLoop(PlantControl(), wet_bulb_c=5.0)
    loop.operator.bRemote = True
    loop.optimizer.nChillers = 1
    loop.optimizer.bFreeCooling = True
    start_kwh = loop.plant.stored_heat_kwh()
    heat_kwh = 0.0
    for second in range(3600):
        if second == 2400:
            loop.plant.cw_pump_fault = [True] * 3       # no condenser water at all
        loop.step()
        heat_kwh += (loop.plant.heat_in_kw() - loop.plant.tower_heat_kw) / 3600 + loop.plant.tank_gain_kwh
        if second == 2399:
            assert loop.plant.mixing_share > 0.2
    assert loop.plant.stored_heat_kwh() - start_kwh == pytest.approx(heat_kwh, abs=0.001)


def test_python_limits_are_the_same_as_in_the_plc():
    path = Path("twincat/CoolingPlant/CoolingPlc/GVLs/GVL_Limits.TcGVL")
    lines = re.findall(r"^\s*(\w+)\s*: \w+ := ([\d.]+);", path.read_text(encoding="utf-8"), re.MULTILINE)
    plc = {name: float(value) for name, value in lines}
    python = {name: float(value) for name, value in vars(plc_limits).items() if name.isupper()}
    assert len(plc) > 30
    assert plc == python


def test_plant_model_and_plc_hold_the_same_condenser_temperature():
    assert settings.CONDENSER_MIN_C == plc_limits.CONDENSER_MIN_C
    assert settings.CONDENSER_SETPOINT_C == plc_limits.CONDENSER_SETPOINT_C
    assert settings.MIXING_VALVE_MAX_SHARE * 100 == plc_limits.MIXING_VALVE_MAX
    assert settings.SERVER_INLET_SETPOINT_C == plc_limits.INLET_SETPOINT_SAFE_C
    assert settings.PLAN_INLET_SETPOINTS_C[0] == plc_limits.INLET_SETPOINT_MIN_C
    assert settings.PLAN_INLET_SETPOINTS_C[-1] == plc_limits.INLET_SETPOINT_MAX_C


def test_cooling_drops_at_the_trip_and_comes_back_slowly():
    loop = ClosedLoop(PlantControl(), wet_bulb_c=15.0)
    loop.run(3600)
    before_kw = loop.plant.chiller_cooling_kw
    loop.plant.chiller_fault[0] = True
    loop.run(2)
    # Each chiller had half of the load. The other one cannot jump to the rest.
    assert loop.plant.chiller_cooling_kw == pytest.approx(before_kw / 2, rel=0.05)
    loop.run(180)
    assert loop.plant.chiller_cooling_kw > 0.95 * before_kw


def test_short_gap_in_the_water_flow_is_damped_by_the_coils():
    loop = ClosedLoop(PlantControl(), 1000.0, 15.0)
    loop.run(3600, step_s=5)
    before_c = loop.plant.server_inlet_c
    loop.plant.chw_pump_fault[0] = True
    loop.highest_inlet_c = 0.0
    loop.run(120)
    assert before_c < loop.highest_inlet_c < before_c + 1.0


def test_pump_speed_is_calm():
    # Without the delay of the coils the speed changed up and down every second.
    loop = ClosedLoop(PlantControl(), 1000.0, 15.0)
    loop.run(3600)
    speeds = []
    loop.watchers.append(lambda now: speeds.append(now.outputs.fChwPumpSpeed))
    loop.run(60)
    assert max(speeds) - min(speeds) < 0.5
