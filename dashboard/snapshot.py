"""Everything the dashboard shows, as one dictionary that can be sent as JSON."""

import csv
from datetime import timedelta
from pathlib import Path

import settings
from live.events import ALARM_TEXTS, CHILLER_STATES
from optimizer.planner import PERIOD_TIMES_H, PERIODS_H
from plant.pumps import pump_power_kw
from plant.tower import fan_power_kw

YEAR_FILE = Path(__file__).parent.parent / "results" / "stage13" / "yearly_results.csv"
ALARM_STATES = {1: "active", 2: "acknowledged", 3: "over"}


def rounded(value, digits=1):
    return round(float(value), digits)


def pump_list(running, commands, trips, speed_percent, power_kw):
    """State of three equal pumps."""
    pumps = []
    for i in range(3):
        state = "running" if running[i] else ("starting" if commands[i] else "standby")
        if trips[i]:
            state = "TRIPPED"
        pumps.append({
            "state": state,
            "speed_percent": rounded(speed_percent, 0) if running[i] else 0,
            "power_kw": rounded(power_kw) if running[i] else 0.0,
        })
    return pumps


def plant_values(system):
    """Values of all units in the drawing."""
    plant, outputs, status = system.loop.plant, system.loop.outputs, system.loop.status
    chw_running, cw_running = plant.chw_pumps_running(), plant.cw_pumps_running()
    chw_each = plant.chw_flow / max(sum(chw_running), 1)
    fan_on = plant.fan_running()
    chillers = [{
        "state": CHILLER_STATES[status.nChillerState[i]],
        "cooling_kw": rounded(plant.chiller_load_kw[i], 0),
        "power_kw": rounded(plant.chiller_unit_power_kw[i], 0),
        "run_hours": rounded(status.fChillerRunHours[i]),
    } for i in range(3)]
    return {
        "chillers": chillers,
        "chw_pumps": pump_list(
            chw_running, outputs.bChwPumpRun, status.nChwPumpTrip, outputs.fChwPumpSpeed,
            pump_power_kw(chw_each, settings.CHW_PUMP_FLOW_M3_PER_H, settings.CHW_PUMP_HEAD_M)),
        "cw_pumps": pump_list(
            cw_running, outputs.bCwPumpRun, status.nCwPumpTrip, 100.0,
            pump_power_kw(settings.CW_PUMP_FLOW_M3_PER_H, settings.CW_PUMP_FLOW_M3_PER_H, settings.CW_PUMP_HEAD_M)),
        "tower": {
            "state": "TRIPPED" if status.nFanTrip else ("running" if fan_on else "off"),
            "fan_percent": rounded(outputs.fFanSpeed, 0) if fan_on else 0,
            "power_kw": rounded(fan_power_kw(outputs.fFanSpeed / 100)) if fan_on else 0.0,
            "heat_kw": rounded(plant.tower_heat_kw, 0),
        },
        "free_cooling": {
            "open": bool(outputs.bFreeCoolingValve),
            "cooling_kw": rounded(plant.free_cooling_kw, 0),
        },
        "tank": {
            "cold_percent": rounded(100 * plant.tank.cold_m3 / settings.TANK_VOLUME_M3),
            "flow_m3_per_h": rounded(plant.tank_flow),
            "cold_c": rounded(plant.tank.cold_c),
            "warm_c": rounded(plant.tank.warm_c),
        },
        "hall": {
            "it_load_kw": rounded(plant.it_load_kw, 0),
            "fan_extra_kw": rounded(plant.server_fan_extra_kw),
            "inlet_c": rounded(plant.server_inlet_c),
            "return_air_c": rounded(plant.return_air_c),
            "limit_c": settings.SERVER_INLET_LIMIT_C,
        },
        # Water temperatures for the pipe colours
        "water_c": {
            "chw_supply": rounded(plant.chw_supply_c),
            "chw_return": rounded(plant.chw_return_c),
            "chiller_inlet": rounded(plant.chiller_inlet_c),
            "tower_supply": rounded(plant.tower_water_c),
            "condenser_in": rounded(plant.condenser_in_c),
            "tower_return": rounded(plant.condenser_out_c),
        },
        "flow_m3_per_h": {"chw": rounded(plant.chw_flow, 0), "cw": rounded(plant.cw_flow, 0)},
        "chw_setpoint_c": rounded(outputs.fChwSetpointC),
    }


def plan_values(system):
    """The plan for 24 hours with its weather forecast."""
    plan = system.plan
    if plan is None:
        return None
    wet_bulbs, _ = system.plan_forecast
    ends_h = PERIODS_H.cumsum()
    return {
        "made_at": (system.start + timedelta(seconds=system.plan_made_at_s)).isoformat(),
        "age_h": (system.time_s - system.plan_made_at_s) / 3600,
        "begin_h": [rounded(e - p, 2) for e, p in zip(ends_h, PERIODS_H)],
        "end_h": [rounded(e, 2) for e in ends_h],
        "middle_h": [rounded(h, 2) for h in PERIOD_TIMES_H],
        "wet_bulb_c": [rounded(v) for v in wet_bulbs],
        "supply_c": [rounded(v) for v in plan.supply_c],
        "chillers": [int(v) for v in plan.chillers],
        "free_cooling": [bool(v) for v in plan.free_cooling],
        "tank_percent": [rounded(100 * v / settings.TANK_VOLUME_M3) for v in plan.tank_m3],
    }


def operating_mode(system):
    """Short text for the top bar."""
    chillers = len(system.loop.chillers_running())
    cooling = f"{chillers} chiller" + ("s" if chillers != 1 else "")
    if system.loop.outputs.bFreeCoolingValve:
        cooling = "Free cooling only" if chillers == 0 else f"Free cooling + {cooling}"
    return cooling


def note_alarm_times(system, since_s):
    """Remember when each alarm came. since_s: {alarm index: seconds}."""
    for i, state in enumerate(system.loop.status.nAlarmState):
        if state in ALARM_STATES:
            since_s.setdefault(i, system.time_s)
        else:
            since_s.pop(i, None)


def alarm_list(system, since_s):
    """Alarms that are active or not acknowledged, the newest first."""
    alarms = [{
        "text": ALARM_TEXTS[i],
        "state": ALARM_STATES[system.loop.status.nAlarmState[i]],
        "time": (system.start + timedelta(seconds=seconds)).isoformat(),
    } for i, seconds in since_s.items()]
    return sorted(alarms, key=lambda a: a["time"], reverse=True)


def message_list(system, number=40):
    """The newest messages first."""
    return [{"time": (system.start + timedelta(seconds=time_s)).isoformat(), "text": text}
            for time_s, text in reversed(system.log.events[-number:])]


def year_results():
    """Yearly numbers of 2025 with the middle value of the extra server power."""
    with open(YEAR_FILE, encoding="utf-8") as file:
        rows = {row["control"]: row for row in csv.DictReader(file)
                if row["case"] == "middle" and row["weather_year"] == str(settings.WEATHER_YEAR)}
    controls = [
        ("Baseline, 10 °C", "baseline_10c"),
        ("Simple rule, 12 °C", "simple_rule_25c"),
        ("Optimizer, lowest PUE", "lowest_cooling"),
        ("Optimizer, lowest total", "lowest_total"),
    ]
    return [{
        "name": name,
        "pue": rounded(rows[key]["yearly_pue"], 3),
        "cooling_mwh": rounded(rows[key]["cooling_mwh"], 0),
        "server_fan_mwh": rounded(rows[key]["server_fan_extra_mwh"], 0),
        "total_mwh": rounded(rows[key]["total_mwh"], 0),
    } for name, key in controls]
