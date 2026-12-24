"""How much do the assumed values change the result?

One assumption is changed at a time. Then the full year is calculated in hourly
steps with the baseline (10 C) and the simple rule (12 C). The optimizer is not
calculated here, because each case would need a new power table and a new year.

Run: python sensitivity_report.py
Writes results/stage6/sensitivity.csv
"""

import multiprocessing
from concurrent.futures import ProcessPoolExecutor

import pandas as pd

import settings

# Name of the case: (file, name of the value, new value)
CASES = {
    "as in the project": None,
    "IT load 700 kW": ("settings", "IT_LOAD_NOMINAL_KW", 700.0),
    "IT load 850 kW": ("settings", "IT_LOAD_NOMINAL_KW", 850.0),
    "cooling tower with 6 K approach": ("settings", "TOWER_DESIGN_APPROACH_K", 6.0),
    "free cooling heat exchanger 30 % smaller": ("settings", "HX_UA_KW_PER_K", 0.70 * settings.HX_UA_KW_PER_K),
    "hall coils 15 % smaller": ("settings", "HALL_COIL_UA_KW_PER_K", 0.85 * settings.HALL_COIL_UA_KW_PER_K),
    "recirculation 5 %": ("settings", "HALL_RECIRCULATION", 0.05),
    "recirculation 20 %": ("settings", "HALL_RECIRCULATION", 0.20),
    "hall fans 25 kW": ("settings", "HALL_FAN_POWER_KW", 25.0),
    "hall fans 80 kW": ("settings", "HALL_FAN_POWER_KW", 80.0),
    "chiller COP 5.5": ("chiller", "REFERENCE_COP", 5.5),
    # Simple estimate. The mixing valve itself is calculated in stage12_report.py.
    "condenser water at least 18.3 C": ("chiller", "CONDENSER_TEMP_MIN_C", 18.3),
    "other loads 5 %": ("settings", "UPS_LOSS_SHARE", 0.02),
    "other loads 12 %": ("settings", "UPS_LOSS_SHARE", 0.09),
}


def run_case(name):
    """Year results of one case. Runs in its own process."""
    # The plant files read some settings while they are imported. So the value is
    # changed first, and each case gets a fresh process.
    settings.CONDENSER_SETPOINT_C = None    # this table is for the plant without the mixing valve
    if CASES[name]:
        file, value_name, value = CASES[name]
        if file == "chiller":
            from plant import chiller
            setattr(chiller, value_name, value)
        else:
            setattr(settings, value_name, value)

    from control.simple_rule import run_simple_rule
    from control.year_run import run_baseline, summary, year_inputs
    inputs = year_inputs(1.0)
    baseline_year, _ = run_baseline(inputs, 10.0, 1.0)
    rule_year = run_simple_rule(inputs, 12.0)
    baseline, rule = summary(baseline_year, 1.0), summary(rule_year, 1.0)
    return {
        "case": name,
        "baseline_mwh": round(baseline["cooling_mwh"]),
        "baseline_pue": round(baseline["yearly_pue"], 3),
        "simple_rule_mwh": round(rule["cooling_mwh"]),
        "simple_rule_pue": round(rule["yearly_pue"], 3),
        "saving_percent": round(100 * (1 - rule["cooling_mwh"] / baseline["cooling_mwh"]), 1),
        "hours_without_chiller": int((rule_year["chillers_on"] == 0).sum()),
        "highest_server_inlet_c": round(max(baseline["highest_server_inlet_c"], rule["highest_server_inlet_c"]), 1),
    }


def main():
    fresh = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(3, mp_context=fresh, max_tasks_per_child=1) as pool:
        table = pd.DataFrame(pool.map(run_case, CASES))
    table.to_csv("results/stage6/sensitivity.csv", index=False)
    print(table.to_string(index=False))


if __name__ == "__main__":
    main()
