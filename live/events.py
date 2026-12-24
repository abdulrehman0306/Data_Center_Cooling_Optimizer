"""Writes down what happens in the plant, like the message list of an operator."""

from plc_link.plant_types import ChillerState

CHILLER_STATES = {
    ChillerState.OFF: "off",
    ChillerState.WAIT_FLOW: "waits for water flow",
    ChillerState.STARTING: "starting",
    ChillerState.RUNNING: "running",
    ChillerState.STOPPING: "stopping",
    ChillerState.TRIPPED: "TRIPPED",
}
CONTROL_MODES = ["plant is off", "PLC uses its own safe setpoints", "PLC follows the optimizer"]
# Same order as in FB_PlantControl
ALARM_TEXTS = (
    [f"chiller {i} tripped" for i in (1, 2, 3)]
    + [f"chilled water pump {i} tripped" for i in (1, 2, 3)]
    + [f"condenser water pump {i} tripped" for i in (1, 2, 3)]
    + ["tower fan tripped", "server inlet above the limit", "chilled water too warm",
       "no heartbeat from the optimizer", "setpoint of the optimizer was limited",
       "not enough units available", "condenser water too cold, free cooling stopped"]
)


def alarm_is_active(state):
    """States 1 and 2: active, or active and acknowledged."""
    return state in (1, 2)


class EventLog:
    """Compares each step with the one before and stores every change."""

    def __init__(self):
        self.events = []        # (seconds, text)
        self.before = None

    def add(self, time_s, text):
        self.events.append((time_s, text))

    def look(self, loop):
        """Called after each step of the closed loop."""
        status, outputs = loop.status, loop.outputs
        now = {
            "chillers": list(status.nChillerState),
            "chw_pumps": list(outputs.bChwPumpRun),
            "cw_pumps": list(outputs.bCwPumpRun),
            "alarms": [alarm_is_active(state) for state in status.nAlarmState],
            "mode": status.nMode,
            "valve": outputs.bFreeCoolingValve,
            "help": status.nHelp,
        }
        if self.before is not None:
            self._compare(loop.time_s, self.before, now)
        self.before = now

    def _compare(self, time_s, old, new):
        for i, active in enumerate(new["alarms"]):
            if active != old["alarms"][i]:
                self.add(time_s, f"Alarm {'on' if active else 'over'}: {ALARM_TEXTS[i]}")
        for i, state in enumerate(new["chillers"]):
            if state != old["chillers"][i]:
                self.add(time_s, f"Chiller {i + 1}: {CHILLER_STATES[state]}")
        for key, name in (("chw_pumps", "Chilled water pump"), ("cw_pumps", "Condenser water pump")):
            for i, on in enumerate(new[key]):
                if on != old[key][i]:
                    self.add(time_s, f"{name} {i + 1}: {'start' if on else 'stop'}")
        if new["mode"] != old["mode"]:
            self.add(time_s, f"Control: {CONTROL_MODES[new['mode']]}")
        if new["valve"] != old["valve"]:
            self.add(time_s, f"Free cooling valve: {'open' if new['valve'] else 'closed'}")
        if new["help"] > old["help"]:
            self.add(time_s, "PLC adds a chiller, because the cooling is too weak")
