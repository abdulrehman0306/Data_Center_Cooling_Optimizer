"""Water-cooled electric chiller with published part-load curves.

Model: Chiller:Electric:EIR of EnergyPlus (the DOE-2 chiller model).
Curves: EnergyPlus data set Chillers.idf, entry
"ElectricEIRChiller McQuay WSC 816kW/6.74COP/Vanes" (from the CoolTools project).
"""

REFERENCE_CAPACITY_KW = 815.8
REFERENCE_COP = 6.74
MIN_PART_LOAD = 0.09

# Range in which the curves are valid.
CHW_TEMP_RANGE_C = (7.22, 12.78)
CONDENSER_TEMP_MIN_C = 12.78
CONDENSER_TEMP_MAX_C = 26.67

# Coefficients for 1, T, T^2, C, C^2, T*C with T = leaving chilled water
# temperature and C = entering condenser water temperature, both in C.
CAPACITY_CURVE = (0.986259, 0.05799373, -0.005355626, -0.0008941705, -0.001670098, 0.004733054)
EFFICIENCY_CURVE = (0.7335321, 0.0004465107, -0.003448575, 0.003770822, -0.0002189675, 0.002400267)
# Coefficients for 1, r, r^2 with r = part load ratio.
PART_LOAD_CURVE = (0.3070136, 0.08654874, 0.6081551)


def _temperature_curve(c, chw_temp_c, condenser_temp_c):
    """Value of a temperature curve.

    Chilled water warmer than 12.78 C is outside the published range. The value
    at the limit is used. Real chillers get better with warmer water, so the
    model shows a bit too much power there, not too little. The same is done
    for condenser water below 12.78 C. Above 26.67 C the curve is continued,
    but the check over the weather year showed no hour that needs this.
    """
    t = min(max(chw_temp_c, CHW_TEMP_RANGE_C[0]), CHW_TEMP_RANGE_C[1])
    w = max(condenser_temp_c, CONDENSER_TEMP_MIN_C)
    return c[0] + c[1] * t + c[2] * t**2 + c[3] * w + c[4] * w**2 + c[5] * t * w


def chiller_capacity_kw(chw_temp_c, condenser_temp_c):
    """Largest cooling power of one chiller in kW at these temperatures."""
    return REFERENCE_CAPACITY_KW * _temperature_curve(CAPACITY_CURVE, chw_temp_c, condenser_temp_c)


def chiller_power_kw(cooling_kw, chw_temp_c, condenser_temp_c):
    """Electric power of one chiller in kW for the given cooling power in kW."""
    if cooling_kw <= 0:
        return 0.0
    capacity_kw = chiller_capacity_kw(chw_temp_c, condenser_temp_c)
    part_load = min(cooling_kw / capacity_kw, 1.0)

    # Below the smallest part load the chiller switches on and off. It runs only
    # part of the time, so the power falls in the same proportion.
    running_share = min(part_load / MIN_PART_LOAD, 1.0)
    r = max(part_load, MIN_PART_LOAD)

    full_load_kw = (
        capacity_kw / REFERENCE_COP
        * _temperature_curve(EFFICIENCY_CURVE, chw_temp_c, condenser_temp_c)
    )
    part_load_factor = PART_LOAD_CURVE[0] + PART_LOAD_CURVE[1] * r + PART_LOAD_CURVE[2] * r**2
    return full_load_kw * part_load_factor * running_share
