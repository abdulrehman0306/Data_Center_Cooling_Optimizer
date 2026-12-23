"""Tests of the pump function block, run on the real TwinCAT runtime."""

import time

import pytest

pytestmark = pytest.mark.twincat

pump = pytest.importorskip("plc_link.pump", exc_type=(ImportError, OSError))


@pytest.fixture
def plc():
    """A connection with the pump stopped, healthy and reset."""
    connection = pump.connect()
    stop_and_reset(connection)
    yield connection
    stop_and_reset(connection)
    connection.close()


def stop_and_reset(plc):
    pump.write_bool(plc, "bSimDriveFault", False)
    pump.write_bool(plc, "bSimNoFeedback", False)
    pump.write_bool(plc, "bStopCmd", True)
    pump.write_bool(plc, "bResetCmd", True)
    pump.wait_for(plc, "bRunCommand", False, timeout_s=1)
    pump.wait_for(plc, "bTripped", False, timeout_s=1)


def start_pump(plc):
    pump.write_bool(plc, "bStartCmd", True)
    pump.wait_for(plc, "bRunning", True, timeout_s=3)


def test_start_and_stop(plc):
    start_pump(plc)
    pump.write_bool(plc, "bStopCmd", True)
    pump.wait_for(plc, "bRunning", False, timeout_s=1)
    assert not pump.read_status(plc)["bTripped"]


def test_drive_fault_trips_and_stays_latched(plc):
    start_pump(plc)
    pump.write_bool(plc, "bSimDriveFault", True)
    pump.wait_for(plc, "bTripped", True, timeout_s=1)
    pump.write_bool(plc, "bSimDriveFault", False)
    time.sleep(0.5)
    status = pump.read_status(plc)
    assert status["bTripped"]
    assert status["nTripCause"] == 1
    assert not status["bRunCommand"]


def test_missing_run_feedback_trips_after_three_seconds(plc):
    pump.write_bool(plc, "bSimNoFeedback", True)
    pump.write_bool(plc, "bStartCmd", True)
    trip_time_s = pump.wait_for(plc, "bTripped", True, timeout_s=5)
    assert pump.read_status(plc)["nTripCause"] == 2
    # The usermode runtime is not real time, so some delay is allowed.
    assert 2.8 <= trip_time_s <= 3.5


def test_reset_does_not_clear_a_fault_that_is_still_there(plc):
    pump.write_bool(plc, "bSimDriveFault", True)
    pump.wait_for(plc, "bTripped", True, timeout_s=1)
    pump.write_bool(plc, "bResetCmd", True)
    time.sleep(0.3)
    assert pump.read_status(plc)["bTripped"]


def test_pump_does_not_restart_after_reset(plc):
    start_pump(plc)
    pump.write_bool(plc, "bSimDriveFault", True)
    pump.wait_for(plc, "bTripped", True, timeout_s=1)
    pump.write_bool(plc, "bSimDriveFault", False)
    pump.write_bool(plc, "bResetCmd", True)
    pump.wait_for(plc, "bTripped", False, timeout_s=1)
    time.sleep(0.5)
    assert not pump.read_status(plc)["bRunCommand"]


def test_run_hours_count_only_while_running(plc):
    before_h = pump.read_status(plc)["fRunHours"]
    time.sleep(1)
    assert pump.read_status(plc)["fRunHours"] == before_h

    start_pump(plc)
    start_h = pump.read_status(plc)["fRunHours"]
    start_s = time.monotonic()
    time.sleep(3)
    counted_s = (pump.read_status(plc)["fRunHours"] - start_h) * 3600
    real_s = time.monotonic() - start_s
    assert counted_s == pytest.approx(real_s, abs=0.3)
