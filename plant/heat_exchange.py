"""Effectiveness of a counterflow heat exchanger (effectiveness-NTU method).

Used for the hall coils, the free cooling heat exchanger and the cooling tower.
"""

import math


def effectiveness(ua_kw_per_k, flow_a_kw_per_k, flow_b_kw_per_k):
    """Share of the largest possible heat that is really transferred (0 to 1).

    ua is the size of the exchanger. The two flows are heat capacity flows: how
    many kW a stream carries for each degree of temperature change.
    """
    smaller = min(flow_a_kw_per_k, flow_b_kw_per_k)
    larger = max(flow_a_kw_per_k, flow_b_kw_per_k)
    if smaller <= 0:
        return 0.0
    ntu = ua_kw_per_k / smaller
    ratio = smaller / larger
    if ratio > 0.999:
        return ntu / (1 + ntu)
    e = math.exp(-ntu * (1 - ratio))
    return (1 - e) / (1 - ratio * e)
