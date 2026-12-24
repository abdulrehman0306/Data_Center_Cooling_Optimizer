"""A better baseline without planning: fixed supply temperature, partial free cooling.

The Stage 4 baseline uses free cooling only when it can do all the work. The
optimizer may also cool the return water with free cooling before it gets to a
chiller. Without this third control, the saving from that would look like a
saving from planning ahead.

The rule: free cooling on or off, whatever needs less power now, and always the
smallest number of chillers that is enough. No tank, no forecast. It changes
without delay or start costs, so it is a little better than a real one.
"""

import pandas as pd

import settings
from plant.plant import plant_step


def run_simple_rule(inputs, chw_supply_c, fan_sensitivity=0.0,
                    inlet_setpoint_c=settings.SERVER_INLET_SETPOINT_C):
    """Simulate the rule. Returns one row per time step, as run_baseline does."""
    rows = []
    for now in inputs.itertuples():
        choices = []
        for free_cooling in (True, False):
            for chillers in ((0, 1, 2) if free_cooling else (1, 2)):
                result = plant_step(now.it_load_kw, now.wet_bulb_c, chw_supply_c, chillers, free_cooling,
                                    fan_sensitivity=fan_sensitivity, inlet_setpoint_c=inlet_setpoint_c)
                enough = (result["missing_cooling_kw"] <= 0.5
                          and result["server_inlet_c"] <= settings.PLAN_INLET_LIMIT_C + 0.001
                          and result["chiller_cooling_kw"] <= chillers * settings.CHILLER_RATED_KW)
                if enough:
                    result.update(chillers_on=chillers, free_cooling_on=free_cooling)
                    choices.append(result)
                    break
        rows.append(min(choices, key=lambda r: r["cooling_power_kw"]))
    return pd.DataFrame(rows, index=inputs.index).join(inputs)
