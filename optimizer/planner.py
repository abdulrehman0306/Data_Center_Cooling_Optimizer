"""Model predictive control: plans the next 24 hours of cooling.

For each period the plan chooses one mode (number of chillers, free cooling) and
a tank flow, so that the whole 24 hours need the least energy. Only the first
15 minutes are used. Then the plan is made again with new measurements.

There are two goals to choose from:
- "cooling": the least cooling energy. In practice this is also the lowest PUE.
- "total": the least energy of the whole site, with the extra power that the
  servers need in warm air.
"""

import warnings
from dataclasses import dataclass

import numpy as np
import pyomo.environ as pyo
from pyomo.common import tee
from pyomo.contrib import appsi

import settings
from optimizer.power_table import (
    INLET_SETPOINTS_C,
    MODES,
    SUPPLY_TEMPS_C,
    TANK_FLOWS_M3_PER_H,
    load_table,
    power_for_periods,
)
from plant.plant import other_loads_kw

NOT_ALLOWED_KW = 1e5

# Pyomo waits up to 0.1 s for the end of the solver messages. That is longer than
# the solving itself, and a year needs about 35000 plans.
tee._poll_rampup_limit = 0.002


def period_lengths_h():
    """Four periods of 15 minutes, then whole hours up to 24 hours."""
    fine = [settings.TIME_STEP_H] * settings.PLAN_FINE_STEPS
    hours_left = settings.PLAN_HOURS - sum(fine)
    return np.array(fine + [1.0] * int(hours_left))


PERIODS_H = period_lengths_h()
# Middle of each period, except the first one: that is "now".
PERIOD_TIMES_H = np.concatenate([[0.0], np.cumsum(PERIODS_H)[:-1] + PERIODS_H[1:] / 2])


@dataclass
class Plan:
    """Settings for each period of the plan. The first entry is used now."""
    supply_c: np.ndarray
    chillers: np.ndarray
    free_cooling: np.ndarray
    tank_flow: np.ndarray       # m3/h, positive = charging
    tank_m3: np.ndarray         # cold water at the end of each period
    power_kw: np.ndarray        # cooling power
    inlet_setpoint_c: np.ndarray  # server inlet temperature that the hall holds


class Planner:
    """goal: "cooling" or "total", see above.
    choose_inlet: True = the plan also chooses the server inlet temperature,
    False = it stays at the fixed setpoint, as in Stages 6 to 10.
    fan_sensitivity: extra server power per degree above 24 C, see servers.py.
    """

    def __init__(self, use_tank=True, goal="cooling", choose_inlet=False, fan_sensitivity=0.0):
        if goal not in ("cooling", "total"):
            raise ValueError(f"Unknown goal: {goal}")
        self.goal = goal
        self.choose_inlet = choose_inlet
        self.fan_sensitivity = fan_sensitivity
        self.table = load_table()
        self.use_tank = use_tank
        self.model = self._build_model()
        self.solver = appsi.solvers.Highs()
        self.solver.highs_options = {"threads": 1, "mip_rel_gap": 0.002, "time_limit": 10.0}
        # Only numbers change between two plans, not the structure of the model.
        self.solver.update_config.check_for_new_or_removed_constraints = False
        self.solver.update_config.check_for_new_or_removed_vars = False
        self.solver.update_config.check_for_new_or_removed_params = False
        self.solver.update_config.update_constraints = False
        self.solver.update_config.update_vars = False
        self.solver.update_config.update_named_expressions = False

    def _build_model(self):
        m = pyo.ConcreteModel()
        m.t = pyo.RangeSet(0, len(PERIODS_H) - 1)
        m.mode = pyo.RangeSet(0, len(MODES) - 1)
        m.flow = pyo.RangeSet(0, len(TANK_FLOWS_M3_PER_H) - 1)

        # Power that counts for the goal: cooling, or cooling and extra server power.
        m.power_kw = pyo.Param(m.t, m.mode, m.flow, mutable=True, initialize=0.0)
        m.tank_start_m3 = pyo.Param(mutable=True, initialize=100.0)
        m.chillers_before = pyo.Param(mutable=True, initialize=2.0)
        m.free_cooling_before = pyo.Param(mutable=True, initialize=0.0)

        # In the next hours the mode is a yes/no decision. Later it may be a mix,
        # which means a part of the hour in each mode. Those hours are planned
        # again many times, and the solver needs much less time this way.
        def mode_domain(m, t, k):
            return pyo.Binary if t < settings.PLAN_STRICT_PERIODS else pyo.UnitInterval
        m.use_mode = pyo.Var(m.t, m.mode, domain=mode_domain)
        # The tank flow may lie between two table values.
        m.weight = pyo.Var(m.t, m.mode, m.flow, bounds=(0, 1))
        volume = settings.TANK_VOLUME_M3
        m.tank_m3 = pyo.Var(m.t, bounds=(0, volume))
        m.tank_outside = pyo.Var(m.t, domain=pyo.NonNegativeReals)
        m.end_missing = pyo.Var(domain=pyo.NonNegativeReals)
        m.chiller_starts = pyo.Var(m.t, domain=pyo.NonNegativeReals)
        m.free_cooling_start = pyo.Var(m.t, domain=pyo.NonNegativeReals)

        m.one_mode = pyo.Constraint(
            m.t, rule=lambda m, t: sum(m.use_mode[t, k] for k in m.mode) == 1)
        m.weights_of_mode = pyo.Constraint(
            m.t, m.mode, rule=lambda m, t, k: sum(m.weight[t, k, f] for f in m.flow) == m.use_mode[t, k])

        def tank_balance(m, t):
            before = m.tank_start_m3 if t == 0 else m.tank_m3[t - 1]
            moved = PERIODS_H[t] * sum(
                TANK_FLOWS_M3_PER_H[f] * m.weight[t, k, f] for k in m.mode for f in m.flow)
            return m.tank_m3[t] == before + moved
        m.tank_balance = pyo.Constraint(m.t, rule=tank_balance)

        # Soft limits with a high price: a plan must also exist when the tank
        # starts slightly outside of them.
        m.tank_low = pyo.Constraint(
            m.t, rule=lambda m, t: m.tank_m3[t] + m.tank_outside[t] >= settings.TANK_MIN_SHARE * volume)
        m.tank_high = pyo.Constraint(
            m.t, rule=lambda m, t: m.tank_m3[t] - m.tank_outside[t] <= settings.TANK_MAX_SHARE * volume)
        # Without this rule every plan would empty the tank at its end.
        last = len(PERIODS_H) - 1
        m.tank_end = pyo.Constraint(expr=m.tank_m3[last] + m.end_missing >= settings.TANK_END_SHARE * volume)

        def chillers_at(m, t):
            return sum(MODES[k][0] * m.use_mode[t, k] for k in m.mode)

        def count_chiller_starts(m, t):
            before = m.chillers_before if t == 0 else chillers_at(m, t - 1)
            return m.chiller_starts[t] >= chillers_at(m, t) - before
        m.count_chiller_starts = pyo.Constraint(m.t, rule=count_chiller_starts)

        def free_cooling_at(m, t):
            return sum(m.use_mode[t, k] for k in m.mode if MODES[k][1])

        def count_free_cooling_starts(m, t):
            before = m.free_cooling_before if t == 0 else free_cooling_at(m, t - 1)
            return m.free_cooling_start[t] >= free_cooling_at(m, t) - before
        m.count_free_cooling_starts = pyo.Constraint(m.t, rule=count_free_cooling_starts)

        energy = sum(PERIODS_H[t] * m.power_kw[t, k, f] * m.weight[t, k, f]
                     for t in m.t for k in m.mode for f in m.flow)
        starts = sum(settings.CHILLER_START_COST_KWH * m.chiller_starts[t]
                     + settings.FREE_COOLING_START_COST_KWH * m.free_cooling_start[t] for t in m.t)
        outside = 100.0 * (sum(m.tank_outside[t] for t in m.t) + m.end_missing)
        m.cost = pyo.Objective(expr=energy + starts + outside)
        return m

    def plan(self, wet_bulbs_c, it_loads_kw, tank, chillers_before, free_cooling_before, supply_before_c,
             inlet_before_c=settings.SERVER_INLET_SETPOINT_C):
        """Make a plan.

        wet_bulbs_c and it_loads_kw have one value for each period, see
        PERIOD_TIMES_H. The first values are the measured ones. Returns a Plan.
        """
        power, server_extra = power_for_periods(
            self.table, wet_bulbs_c, it_loads_kw, tank.cold_c, tank.warm_c, self.fan_sensitivity)
        allowed = ~np.isnan(power)
        if not self.use_tank:
            allowed[..., TANK_FLOWS_M3_PER_H != 0] = False
        if not self.choose_inlet:
            allowed[:, INLET_SETPOINTS_C != settings.SERVER_INLET_SETPOINT_C] = False
        power = np.where(allowed, power, NOT_ALLOWED_KW)

        # What the plan makes as small as possible.
        cost = power
        if self.goal == "total":
            # More server power also means more UPS and transformer losses.
            cost = power + server_extra + other_loads_kw(server_extra)

        # The best temperatures do not depend on the other periods. Many are
        # almost equally good, so a small price keeps the plan near the present
        # ones. Water and server inlet temperature are chosen together: "pair" is
        # one number for both.
        change_k = (np.abs(INLET_SETPOINTS_C - inlet_before_c)[:, None]
                    + np.abs(SUPPLY_TEMPS_C - supply_before_c))
        price = settings.SETPOINT_CHANGE_COST_KW_PER_K * change_k[None, :, :, None, None]
        pairs = (len(PERIODS_H), change_k.size, len(MODES), len(TANK_FLOWS_M3_PER_H))
        best_pair = (cost + price).reshape(pairs).argmin(axis=1)
        best_power = np.take_along_axis(power.reshape(pairs), best_pair[:, None], axis=1)[:, 0]
        best_cost = np.take_along_axis(cost.reshape(pairs), best_pair[:, None], axis=1)[:, 0]
        best_inlet, best_supply = np.unravel_index(best_pair, change_k.shape)

        m = self.model
        for (t, k, f), value in np.ndenumerate(best_cost):
            m.power_kw[t, k, f] = value
        m.tank_start_m3 = tank.cold_m3
        m.chillers_before = chillers_before
        m.free_cooling_before = float(free_cooling_before)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            self.solver.solve(m)
        return self._read_plan(best_inlet, best_supply, best_power)

    def _read_plan(self, best_inlet, best_supply, best_power):
        m = self.model
        n = len(PERIODS_H)
        plan = Plan(*[np.zeros(n) for _ in range(7)])
        for t in range(n):
            # Later periods may mix modes. The main mode is shown, the other
            # values are the mean over the mix.
            k = max(m.mode, key=lambda i: m.use_mode[t, i].value)
            plan.chillers[t], plan.free_cooling[t] = MODES[k]
            weights = np.array([[m.weight[t, i, f].value for f in m.flow] for i in m.mode])
            weights = np.clip(weights, 0, None)
            weights /= weights.sum()
            plan.tank_flow[t] = (weights @ TANK_FLOWS_M3_PER_H).sum()
            plan.supply_c[t] = (weights * SUPPLY_TEMPS_C[best_supply[t]]).sum()
            # Rounded, because the weights add up to 1 only within the computer's accuracy.
            plan.inlet_setpoint_c[t] = (weights * INLET_SETPOINTS_C[best_inlet[t]]).sum().round(9)
            plan.power_kw[t] = (weights * best_power[t]).sum()
            plan.tank_m3[t] = m.tank_m3[t].value
        return plan
