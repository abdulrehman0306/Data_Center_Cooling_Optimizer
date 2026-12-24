"""Extra power of the servers when their inlet air gets warm.

Servers turn their own fans faster in warm air. This power comes out of the
server's power supply, so it is measured as IT power and not as cooling power.

The model: no change up to 24 C, above that a rise in proportion to the
temperature, in percent of the IT load per degree.
- The size of the rise comes from measurements in two Swiss data centers. They
  measured whole server rooms, not the fans alone, so this includes everything
  in the servers that needs more power in warm air.
- The 24 C come from another source, a white paper about server fans. The Swiss
  study saw no such starting point between 23 and 29 C.
ASSUMPTION: these published values are used for an assumed hall. Nothing was
measured in this hall.
"""

import settings


def server_fan_extra_kw(it_load_kw, server_inlet_c, sensitivity_per_k):
    """Extra server power in kW, compared with an inlet of 24 C or colder.

    sensitivity_per_k: share of the IT load per degree, for example 0.0035.
    """
    degrees_above = max(server_inlet_c - settings.SERVER_FAN_THRESHOLD_C, 0.0)
    return it_load_kw * sensitivity_per_k * degrees_above
