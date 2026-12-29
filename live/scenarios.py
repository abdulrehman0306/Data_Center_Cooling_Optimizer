"""Test scenarios for the live system, each one can be repeated exactly.

Run: python -m live.scenarios chiller_trip              on TwinCAT, fast
     python -m live.scenarios chiller_trip --speed 30   30 times real time
     python -m live.scenarios all --copy                Python copy of the PLC
Writes a summary, the messages and the values to results/stage7.
"""

import argparse
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from control import plc_limits as limits
from live.system import LiveSystem, Pace
from optimizer.planner import Planner
from optimizer.power_table import load_table

OUTPUT = Path("results/stage7")
WARM_UP_H = 3               # before the scenario, so that the plant is settled
WARM_UP_STEP_S = 5.0

# When the plant counts as stable
STABLE_SUPPLY_K = 0.5       # supply water this close to its setpoint
STABLE_INLET_C = 26.0       # the optimizer plans up to this value
STABLE_FOR_S = 300


@dataclass
class Scenario:
    title: str
    begin: str              # UTC time in the weather year
    hours: float
    step_s: float = 1.0
    # What happens: (seconds after the begin, text, function of the system)
    actions: list = field(default_factory=list)


def trip_first_running_chiller(system):
    number = system.loop.chillers_running()[0]
    system.loop.plant.chiller_fault[number - 1] = True


def trip_first_running_chw_pump(system):
    number = list(system.loop.outputs.bChwPumpRun).index(True)
    system.loop.plant.chw_pump_fault[number] = True


# The hot day is the day of 2025 with the highest mean wet-bulb temperature. The
# tower feels the wet-bulb temperature, not the air temperature.
SCENARIOS = {
    "chiller_trip": Scenario(
        "Chiller trip on a hot afternoon", "2025-08-14 12:00", 1.0,
        actions=[(60, "FAULT: a running chiller fails", trip_first_running_chiller)]),
    "pump_trip": Scenario(
        "Chilled water pump trip on a hot afternoon", "2025-08-14 12:00", 1.0,
        actions=[(60, "FAULT: a running chilled water pump fails", trip_first_running_chw_pump)]),
    "heatwave": Scenario("Heatwave day", "2025-08-14 00:00", 24.0, step_s=5.0),
    "optimizer_stops": Scenario(
        "Optimizer stops for one hour", "2025-04-15 10:00", 2.5,
        actions=[(60, "FAULT: the optimizer program stops", LiveSystem.stop_optimizer),
                 (3660, "The optimizer program is started again", LiveSystem.start_optimizer)]),
    "winter_night": Scenario("Winter night with free cooling only", "2025-01-13 20:00", 12.0, step_s=5.0),
}


def is_stable_now(system):
    """Supply water at its setpoint, servers cool, and all needed units running."""
    loop = system.loop
    return (
        abs(loop.plant.chw_supply_c - loop.outputs.fChwSetpointC) <= STABLE_SUPPLY_K
        and loop.plant.server_inlet_c <= STABLE_INLET_C
        and len(loop.chillers_running()) >= loop.status.nChillersNeeded
        and sum(loop.plant.chw_pumps_running()) >= limits.UNITS_ON_DUTY
    )


class Judge:
    """Measures one scenario: time until stable, highest inlet, broken limits."""

    def __init__(self):
        self.event_at_s = None
        self.stable_since_s = None
        self.stable_after_s = []        # one value for each action, None = never
        self.highest_inlet_c = 0.0
        self.highest_supply_c = 0.0
        self.no_flow_s = [0.0] * 3
        self.broken = {}            # limit: seconds

    def start_event(self, time_s):
        """The time until stable counts from here."""
        self.event_at_s = time_s
        self.stable_since_s = None
        self.stable_after_s.append(None)

    def look(self, system, step_s):
        plant = system.loop.plant
        self.highest_inlet_c = max(self.highest_inlet_c, plant.server_inlet_c)
        self.highest_supply_c = max(self.highest_supply_c, plant.chw_supply_c)

        if is_stable_now(system):
            if self.stable_since_s is None:
                self.stable_since_s = system.time_s
            long_enough = system.time_s - self.stable_since_s >= STABLE_FOR_S
            if self.stable_after_s and self.stable_after_s[-1] is None and long_enough:
                self.stable_after_s[-1] = self.stable_since_s - self.event_at_s
        else:
            self.stable_since_s = None

        cold_percent = system.loop.inputs.fTankColdPercent
        checks = {
            "server inlet above 27 °C": plant.server_inlet_c > limits.INLET_ALARM_C,
            "server inlet above the warning of 26.5 °C": plant.server_inlet_c > limits.INLET_WARNING_C,
            # The PLC stops the tank flow in the step after the limit is reached.
            "tank outside 5 to 95 %": not (limits.TANK_EMPTY_PERCENT - 0.2 <= cold_percent
                                           <= limits.TANK_FULL_PERCENT + 0.2),
            "chiller on without water flow": self._chiller_without_flow(system.loop, step_s),
        }
        for name, is_broken in checks.items():
            if is_broken:
                self.broken[name] = self.broken.get(name, 0.0) + step_s

    def _chiller_without_flow(self, loop, step_s):
        """The interlock may need FLOW_LOST_S and one step to switch off."""
        for i in range(3):
            flow = loop.inputs.bChwFlow[i] and loop.inputs.bCwFlow[i]
            bad = loop.outputs.bChillerRun[i] and not flow
            self.no_flow_s[i] = self.no_flow_s[i] + step_s if bad else 0.0
        return max(self.no_flow_s) > limits.FLOW_LOST_S + step_s


def warm_up(system, seconds=WARM_UP_H * 3600):
    """Run the plant until the scenario begins, without messages."""
    for _ in range(round(seconds / WARM_UP_STEP_S)):
        system.step(WARM_UP_STEP_S)
    system.log.events.clear()
    system.energy_kwh = system.total_energy_kwh = 0.0


class ScenarioRun:
    """One scenario on a live system that is already warmed up.

    Used by the command line and by the dashboard, so both do the same.
    """

    def __init__(self, name, system):
        self.name = name
        self.scenario = SCENARIOS[name]
        self.system = system
        self.begin_s = system.time_s
        self.begin_kwh = system.energy_kwh
        self.judge = Judge()
        self.actions = list(self.scenario.actions)
        self.pue_sum = 0.0
        self.steps = 0

    @property
    def seconds(self):
        """Seconds since the scenario began."""
        return self.system.time_s - self.begin_s

    def is_over(self):
        return self.seconds >= self.scenario.hours * 3600

    def step(self):
        """One step of the live system, with the fault if it is time for it."""
        system, step_s = self.system, self.scenario.step_s
        if self.actions and self.seconds >= self.actions[0][0]:
            _, text, action = self.actions.pop(0)
            self.judge.start_event(system.time_s)
            system.log.add(system.time_s, text)
            action(system)
        system.step(step_s)
        self.judge.look(system, step_s)
        self.pue_sum += system.values()["pue"]
        self.steps += 1

    def summary(self):
        judge = self.judge
        return {
            "scenario": self.name,
            "seconds_until_stable": " / ".join(
                "never" if s is None else f"{s:.0f}" for s in judge.stable_after_s) or "no fault",
            "highest_server_inlet_c": round(judge.highest_inlet_c, 2),
            "highest_chw_supply_c": round(judge.highest_supply_c, 2),
            "cooling_kwh": round(self.system.energy_kwh - self.begin_kwh, 1),
            "mean_pue": round(self.pue_sum / max(self.steps, 1), 3),
            "broken_limits": "; ".join(f"{k} ({v:.0f} s)" for k, v in judge.broken.items()) or "none",
        }


def scenario_start(name):
    """Start time of the live system, some hours before the scenario."""
    return pd.Timestamp(SCENARIOS[name].begin) - pd.Timedelta(hours=WARM_UP_H)


def run_scenario(name, control, planner=None, speed=0, hours=None):
    """Run one scenario. Returns (summary, messages, values)."""
    system = LiveSystem(control, scenario_start(name), planner)
    warm_up(system)
    run = ScenarioRun(name, system)
    pace = Pace(speed)
    rows = []
    while run.seconds < (hours or run.scenario.hours) * 3600:
        run.step()
        rows.append(system.values())
        pace.wait(run.scenario.step_s)

    values = pd.DataFrame(rows)
    values["time_s"] -= run.begin_s
    messages = pd.DataFrame(
        [(round(time_s - run.begin_s), text) for time_s, text in system.log.events],
        columns=["time_s", "message"])
    return run.summary(), messages, values


def make_control(use_copy):
    """The real PLC, or the Python copy of its rules."""
    if use_copy:
        from control.plc_rules import PlantControl
        return PlantControl()
    from plc_link.plant_link import TwinCatControl
    return TwinCatControl()


def main():
    parser = argparse.ArgumentParser(description="Run a scenario on the live system")
    parser.add_argument("name", choices=[*SCENARIOS, "all"])
    parser.add_argument("--copy", action="store_true", help="Python copy instead of TwinCAT")
    parser.add_argument("--speed", type=float, default=0, help="30 = 30 times real time, 0 = fastest")
    args = parser.parse_args()

    load_table()
    planner = Planner()
    folder = OUTPUT / ("copy" if args.copy else "twincat")
    folder.mkdir(parents=True, exist_ok=True)
    for name in (SCENARIOS if args.name == "all" else [args.name]):
        control = make_control(args.copy)
        try:
            summary, messages, values = run_scenario(name, control, planner, args.speed)
        finally:
            control.close()
        pd.Series(summary).to_csv(folder / f"{name}_summary.csv", header=False)
        messages.to_csv(folder / f"{name}_messages.csv", index=False)
        # One row for each 30 s is enough for the plots.
        values[values["time_s"] % 30 == 0].round(3).to_csv(folder / f"{name}_values.csv", index=False)
        print(f"\n=== {SCENARIOS[name].title}")
        for key, value in summary.items():
            print(f"{key:26} {value}")
        for row in messages.itertuples():
            print(f"  {row.time_s:6d} s  {row.message}")


if __name__ == "__main__":
    main()
