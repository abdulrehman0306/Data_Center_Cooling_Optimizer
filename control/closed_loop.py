"""Runs the live plant together with a control, step by step.

The control is either the PLC (TwinCatControl) or its Python copy (PlantControl).
"""

from plant.live import LivePlant
from plc_link.plant_types import ChillerState, OperatorCommands, OptimizerSetpoints, PlantOutputs


class ClosedLoop:
    def __init__(self, control, it_load_kw=1000.0, wet_bulb_c=10.0):
        self.control = control
        self.plant = LivePlant(it_load_kw, wet_bulb_c)
        self.optimizer = OptimizerSetpoints(fChwSetpointC=10.0, fInletSetpointC=25.0, nChillers=2)
        self.optimizer_alive = True
        self.operator = OperatorCommands(bEnable=True, bRemote=False)
        self.outputs = PlantOutputs()
        self.status = None
        self.inputs = None
        self.time_s = 0.0
        self.highest_inlet_c = 0.0
        self.watchers = []      # functions called after each step

    def step(self, step_s=1.0):
        """One round like in a real PLC: read inputs, decide, write outputs."""
        if self.optimizer_alive:
            self.optimizer.nHeartbeat += 1
        self.inputs = self.plant.sensors()
        self.outputs, self.status = self.control.step(self.inputs, self.optimizer, self.operator, step_s)
        self.operator.bReset = False
        self.operator.bAcknowledge = False
        self.plant.step(self.outputs, step_s)
        self.time_s += step_s
        self.highest_inlet_c = max(self.highest_inlet_c, self.plant.server_inlet_c)
        for watcher in self.watchers:
            watcher(self)

    def run(self, seconds, step_s=1.0):
        for _ in range(round(seconds / step_s)):
            self.step(step_s)

    def run_until(self, condition, timeout_s, step_s=1.0):
        """Run until condition(loop) is true. Returns the seconds it took."""
        start_s = self.time_s
        while not condition(self):
            if self.time_s - start_s >= timeout_s:
                raise TimeoutError(f"Condition not reached within {timeout_s} s")
            self.step(step_s)
        return self.time_s - start_s

    def chillers_running(self):
        """Numbers of the chillers in the state running."""
        return [i + 1 for i in range(3) if self.status.nChillerState[i] == ChillerState.RUNNING]
