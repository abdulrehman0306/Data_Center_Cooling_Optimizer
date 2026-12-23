"""Steps the plant control in the TwinCAT PLC over ADS."""

import time

import pyads

from plc_link.plant_types import PlantOutputs, PlantStatus
from plc_link.pump import connect


class TwinCatControl:
    """The PLC in step mode. Same step() as PlantControl in control/plc_rules.py."""

    def __init__(self):
        self.plc = connect()
        # Restart the PLC program, so every run begins from the same state.
        self.plc.write_control(pyads.ADSSTATE_RESET, 0, 0, pyads.PLCTYPE_INT)
        self.plc.write_control(pyads.ADSSTATE_RUN, 0, 0, pyads.PLCTYPE_INT)
        time.sleep(0.2)
        self.request = 0
        self.sent_step_s = None
        self.last_request_at = 0.0
        # A handle is the address of a variable in the PLC. Asking for it once
        # saves two extra messages for every read and write.
        self.handles = {}
        self._write("bStepMode", True, pyads.PLCTYPE_BOOL)

    def _handle(self, name):
        if name not in self.handles:
            self.handles[name] = self.plc.get_handle("GVL_Plant." + name)
        return self.handles[name]

    def _write(self, name, value, plc_type):
        self.plc.write_by_name("", value, plc_type, handle=self._handle(name))

    def _read(self, name, plc_type):
        return self.plc.read_by_name("", plc_type, handle=self._handle(name))

    def step(self, inputs, optimizer, operator, step_s):
        """One control step in the PLC. Returns (PlantOutputs, PlantStatus)."""
        self._write("stInputs", inputs, type(inputs))
        self._write("stOptimizer", optimizer, type(optimizer))
        self._write("stOperator", operator, type(operator))
        paused = time.monotonic() - self.last_request_at > 2.0
        if step_s != self.sent_step_s or paused:
            # A longer pause ends the step mode in the PLC, so it is set again here.
            self._write("bStepMode", True, pyads.PLCTYPE_BOOL)
            self._write("fStepLengthS", step_s, pyads.PLCTYPE_LREAL)
            self.sent_step_s = step_s
        self._request_step()
        return self._read("stOutputs", PlantOutputs), self._read("stStatus", PlantStatus)

    def hold(self):
        """Ask for a step of 0 s. Call it every second or so during a pause.

        The PLC then waits. Without requests it would go back to live mode after
        5 s and its timers would go on without the plant.
        """
        self._write("bStepMode", True, pyads.PLCTYPE_BOOL)
        self._write("fStepLengthS", 0.0, pyads.PLCTYPE_LREAL)
        self.sent_step_s = 0.0
        self._request_step()

    def _request_step(self):
        # The request comes last, when all values are in the PLC.
        self.request += 1
        self._write("nStepRequest", self.request, pyads.PLCTYPE_UDINT)
        end = time.monotonic() + 3
        while self._read("nStepDone", pyads.PLCTYPE_UDINT) != self.request:
            if time.monotonic() > end:
                raise TimeoutError("The PLC did not answer. Is it in run mode?")
        self.last_request_at = time.monotonic()

    def close(self):
        self._write("bStepMode", False, pyads.PLCTYPE_BOOL)
        for handle in self.handles.values():
            self.plc.release_handle(handle)
        self.plc.close()
