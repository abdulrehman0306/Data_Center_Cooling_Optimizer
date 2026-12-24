"""Compares the TwinCAT program with its Python copy, step by step.

The PLC controls the plant. The copy gets exactly the same inputs and must give
the same answer in every step.
"""

import random

import pytest

from control import plc_limits as limits
from control.closed_loop import ClosedLoop
from control.plc_rules import PlantControl
from plc_link.plant_types import as_dict

pytestmark = pytest.mark.twincat


class BothControls:
    """Asks the PLC and the copy, and compares the answers."""

    def __init__(self, plc):
        self.plc = plc
        self.copy = PlantControl()
        self.steps = 0
        self.states_seen = set()
        self.run_hours_start = None

    def step(self, inputs, optimizer, operator, step_s):
        copy_answer = self.copy.step(inputs, optimizer, operator, step_s)
        plc_answer = self.plc.step(inputs, optimizer, operator, step_s)
        self.steps += 1
        for plc_part, copy_part in zip(plc_answer, copy_answer):
            self.compare(as_dict(plc_part), as_dict(copy_part))
        self.states_seen.update(plc_answer[1].nChillerState)
        return plc_answer

    def compare(self, plc, copy):
        if "fChillerRunHours" in plc:
            # The PLC keeps its run hours after a restart, so only the increase counts.
            hours = plc["fChillerRunHours"]
            if self.run_hours_start is None:
                self.run_hours_start = hours
            plc["fChillerRunHours"] = [h - s for h, s in zip(hours, self.run_hours_start)]
        for name, value in copy.items():
            assert plc[name] == pytest.approx(value, abs=1e-6), f"{name} in step {self.steps}"


@pytest.fixture
def both():
    link = pytest.importorskip("plc_link.plant_link", exc_type=(ImportError, OSError))
    plc = link.TwinCatControl()
    yield BothControls(plc)
    plc.close()


def test_same_decisions_in_a_planned_day_with_faults(both):
    loop = ClosedLoop(both, wet_bulb_c=6.0)
    loop.run(60)
    loop.operator.bRemote = True
    loop.optimizer.fChwSetpointC = 12.0
    loop.optimizer.fInletSetpointC = 26.0
    loop.optimizer.fTankFlowM3h = 30.0
    loop.run(600, step_s=5)

    loop.plant.chiller_fault[0] = True              # standby takes over
    loop.run(90)
    loop.plant.chiller_fault[0] = False
    loop.operator.bAcknowledge = True
    loop.run(5)
    loop.operator.bReset = True
    loop.run(5)

    loop.plant.cw_pump_no_feedback[1] = True        # pump takeover
    loop.run(30)
    loop.plant.wet_bulb_c = -6.0                    # free cooling
    loop.optimizer.nChillers = 0
    loop.optimizer.bFreeCooling = True
    loop.optimizer.fTankFlowM3h = -40.0
    loop.run(2400, step_s=5)
    loop.optimizer.nChillers = 1                    # the mixing valve has work
    loop.run(900, step_s=5)
    loop.optimizer_alive = False                    # watchdog
    loop.run(180, step_s=2)
    loop.optimizer_alive = True
    loop.run(60, step_s=5)
    loop.operator.bEnable = False
    loop.run(120)

    assert both.states_seen == {0, 1, 2, 3, 4, 5}


def test_same_decisions_when_the_condenser_water_is_too_cold(both):
    loop = ClosedLoop(both, wet_bulb_c=7.0)
    loop.operator.bRemote = True
    loop.optimizer.nChillers = 1
    loop.optimizer.bFreeCooling = True
    loop.optimizer.fChwSetpointC = 12.0
    loop.plant.mixing_valve_stuck = True
    loop.run(3600, step_s=5)
    assert loop.status.bFreeCoolingBlocked
    loop.plant.condenser_sensor_error_k = -10.0     # now a chiller must trip
    loop.run(limits.CONDENSER_TRIP_S + 60)
    assert 6 in list(loop.status.nChillerTrip)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_same_decisions_with_random_events(both, seed):
    """Random setpoints and faults find cases that nobody thought of."""
    choose = random.Random(seed)
    loop = ClosedLoop(both, it_load_kw=choose.uniform(500, 1050), wet_bulb_c=choose.uniform(-8, 23))
    loop.operator.bRemote = True
    for _ in range(40):
        fault_list = choose.choice([
            loop.plant.chiller_fault, loop.plant.chw_pump_fault, loop.plant.cw_pump_fault,
            loop.plant.chiller_no_feedback, loop.plant.cw_pump_no_feedback,
        ])
        fault_list[choose.randrange(3)] = choose.random() < 0.3
        loop.plant.fan_fault = choose.random() < 0.05
        loop.plant.wet_bulb_c += choose.uniform(-3, 3)
        loop.optimizer.fChwSetpointC = choose.uniform(6, 18)
        loop.optimizer.fInletSetpointC = choose.uniform(22, 28)
        loop.plant.mixing_valve_stuck = choose.random() < 0.3
        loop.plant.condenser_sensor_error_k = choose.choice([0.0, 0.0, -5.0])
        loop.optimizer.nChillers = choose.randrange(-1, 5)
        loop.optimizer.bFreeCooling = choose.random() < 0.5
        loop.optimizer.fTankFlowM3h = choose.uniform(-80, 80)
        loop.optimizer_alive = choose.random() < 0.85
        loop.operator.bEnable = choose.random() < 0.95
        loop.operator.bReset = choose.random() < 0.4
        loop.operator.bAcknowledge = choose.random() < 0.3
        seconds, step_s = choose.choice([(20, 1), (60, 2), (300, 5)])
        loop.run(seconds, step_s)
