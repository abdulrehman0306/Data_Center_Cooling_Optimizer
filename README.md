# Data Center Cooling Optimizer

Work in progress. The goal is a simulated chilled water cooling plant for a data center, controlled by a Beckhoff TwinCAT 3 PLC program, with a Python optimizer that plans the cooling ahead.

## Stage 1: first PLC program and Python link

- `twincat/`: the TwinCAT project. One pump with start, stop, run feedback, two latched trips with reset, and a run-hours counter. The drive and motor are simulated in the PLC for now.
- `plc_link/pump.py`: reads and writes the PLC variables from Python over ADS.
- `pump_demo.py`: starts, trips, resets and stops the pump from Python.
- `tests/`: tests that run on the TwinCAT runtime.

The PLC program runs in the TwinCAT 3 Usermode Runtime (TC1700). It runs the same PLC code as the real-time runtime, but Windows can delay a cycle, so the timing is not guaranteed. The real-time runtime cannot be used on a computer where Hyper-V features (WSL 2, Docker Desktop) are on.

### How to run it

You need Windows, Python and TwinCAT 3.1 Build 4026 with these packages: `TwinCAT.Standard.XAE` and `TC170x.UsermodeRuntime.XAR`.

1. Install the Python packages: `pip install -r requirements.txt`
2. Open `twincat/CoolingPlant.sln` and create the 7-day trial licence under SYSTEM > License.
3. Build the program and load it into the runtime: `powershell -File twincat\build_and_load.ps1 -Load`. The script prints the AMS Net ID of the runtime.
4. Set the environment variable `TWINCAT_AMS_NET_ID` to that address.
5. Run `python pump_demo.py` or `pytest`.
