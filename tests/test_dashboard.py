"""Tests of the dashboard: the runner thread, the orders and the web server."""

import json
import time

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from dashboard.runner import Runner
from dashboard.server import create_app

ADDRESS = "http://localhost:8060"


def wait_for(runner, condition, timeout_s=60):
    """Wait until the snapshot of the runner fulfils the condition."""
    end = time.monotonic() + timeout_s
    while not condition(runner.latest):
        assert runner.latest["phase"] != "error", runner.latest["text"]
        assert time.monotonic() < end, "The dashboard did not get there in time"
        time.sleep(0.05)
    return runner.latest


@pytest.fixture(params=["copy", pytest.param("twincat", marks=pytest.mark.twincat)])
def runner(request):
    if request.param == "twincat":
        pytest.importorskip("plc_link.plant_link", exc_type=(ImportError, OSError))
    runner = Runner(use_copy=request.param == "copy")
    runner.start()
    wait_for(runner, lambda s: s["phase"] == "running", 120)
    yield runner
    runner.stop()


def test_snapshot_can_be_sent_as_json(runner):
    text = json.dumps(runner.latest, allow_nan=False)
    assert "server_inlet" not in text       # no raw names of the model
    assert len(runner.latest["plant"]["chillers"]) == 3
    assert len(runner.latest["plan"]["wet_bulb_c"]) == 27


def test_total_power_and_server_fans_fit_together(runner):
    s = wait_for(runner, lambda s: s["phase"] == "running" and s["top"]["total_kwh"] > 0)
    top, hall = s["top"], s["plant"]["hall"]
    # 0.425 % of the IT load for each degree above 24 C, here at about 25 C
    assert top["server_fan_extra_kw"] == pytest.approx(
        0.00425 * hall["it_load_kw"] * (hall["inlet_c"] - 24), abs=0.3)
    it_power_kw = hall["it_load_kw"] + top["server_fan_extra_kw"]
    # The other loads of the site are 8 % of the IT power.
    assert top["total_power_kw"] == pytest.approx(1.08 * it_power_kw + top["cooling_power_kw"], abs=2)
    assert top["pue"] == pytest.approx(top["total_power_kw"] / it_power_kw, abs=0.003)


def test_operator_can_clear_a_chiller_trip(runner):
    runner.order({"do": "speed", "value": 300})
    runner.order({"do": "scenario", "value": "chiller_trip"})
    wait_for(runner, lambda s: s["phase"] == "starting")
    s = wait_for(runner, lambda s: s.get("alarms"), 120)
    assert s["alarms"][0]["text"] == "chiller 1 tripped"
    assert s["alarms"][0]["time"].endswith("12:01:01+00:00")
    assert s["plant"]["chillers"][0]["state"] == "TRIPPED"

    runner.order({"do": "acknowledge"})
    wait_for(runner, lambda s: s["alarms"] and s["alarms"][0]["state"] == "acknowledged")
    runner.order({"do": "repair"})
    runner.order({"do": "reset"})
    s = wait_for(runner, lambda s: not s["alarms"])
    assert s["plant"]["chillers"][0]["state"] != "TRIPPED"


def test_pause_stops_the_plant_time(runner):
    runner.order({"do": "pause", "value": True})
    before = wait_for(runner, lambda s: s["phase"] == "paused")["clock"]
    time.sleep(1.5)
    assert runner.latest["clock"] == before
    runner.order({"do": "pause", "value": False})
    s = wait_for(runner, lambda s: s["phase"] == "running" and s["clock"] != before)
    assert s["top"]["control_mode"] == 2        # the PLC did not lose the optimizer


def test_scenario_in_the_dashboard_gives_the_result_of_the_command_line():
    from control.plc_rules import PlantControl
    from live.scenarios import run_scenario
    runner = Runner(use_copy=True)
    runner.order({"do": "scenario", "value": "pump_trip"})
    runner.order({"do": "speed", "value": 300})
    runner.start()
    s = wait_for(runner, lambda s: s.get("scenario") and s["scenario"]["result"])
    runner.stop()
    summary, _, _ = run_scenario("pump_trip", PlantControl())
    assert s["scenario"]["result"] == summary


@pytest.mark.parametrize("message", [
    {}, {"do": "format"}, {"do": "speed", "value": 1e9}, {"do": "speed", "value": [1]},
    {"do": "scenario", "value": "unknown"}, {"do": "scenario", "value": {}}, {"do": "pause", "value": "yes"},
])
def test_wrong_orders_are_refused(message):
    assert not Runner(use_copy=True).order(message)


def test_error_of_the_plc_is_shown():
    def broken(use_copy):
        raise ConnectionError("PLC not found")
    runner = Runner(use_copy=False, make=broken)
    runner.start()
    end = time.monotonic() + 20
    while runner.latest["phase"] != "error" and time.monotonic() < end:
        time.sleep(0.05)
    assert "PLC not found" in runner.latest["text"]
    runner.stop()


class QuietRunner:
    """Stands in for the runner where only the web server is tested."""

    def __init__(self):
        self.latest = {"phase": "starting", "text": "test", "percent": 0}
        self.orders = []

    def start(self): pass
    def stop(self): pass
    def order(self, message): self.orders.append(message)


def test_browser_gets_snapshots_and_sends_orders():
    quiet = QuietRunner()
    with TestClient(create_app(quiet), base_url=ADDRESS) as client:
        assert "Cooling plant" in client.get("/").text
        info = client.get("/api/info").json()
        assert len(info["scenarios"]) == 5
        assert info["year"][0]["cooling_mwh"] == 1867
        assert info["year"][-1]["total_mwh"] == 10598
        with client.websocket_connect("/ws", headers={"origin": ADDRESS, "host": "localhost:8060"}) as socket:
            assert socket.receive_json() == quiet.latest
            socket.send_json({"do": "acknowledge"})
            quiet.latest = {"phase": "paused"}
            assert socket.receive_json() == {"phase": "paused"}
        assert quiet.orders == [{"do": "acknowledge"}]


def test_other_web_pages_cannot_control_the_plant():
    with TestClient(create_app(QuietRunner()), base_url=ADDRESS) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/ws", headers={"origin": "http://example.com", "host": "localhost:8060"}):
                pass
        assert client.get("/", headers={"host": "example.com"}).status_code == 400
