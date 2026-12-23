"""Weather and load forecast for the planner.

Perfect: the measured values of the next 24 hours, which nobody knows in reality.
With error: the measured values plus an ASSUMED random error. The error grows
with the time ahead, and neighbouring hours have similar errors, as in a real
forecast that is too warm for the whole afternoon.
"""

import numpy as np

import settings
from optimizer.planner import PERIOD_TIMES_H


class Forecast:
    def __init__(self, inputs, with_error, seed=settings.FORECAST_SEED):
        self.wet_bulb_c = inputs["wet_bulb_c"].to_numpy()
        self.it_load_kw = inputs["it_load_kw"].to_numpy()
        self.hours = np.arange(len(inputs)) * settings.TIME_STEP_H
        self.with_error = with_error
        self.random = np.random.default_rng(seed)
        self.issued_h = None

    def _new_forecast(self, now_h):
        """Draw the errors of a new forecast, one value for each hour ahead."""
        n = settings.PLAN_HOURS + settings.FORECAST_NEW_EVERY_H + 1
        growth = np.arange(n) / 24.0
        spread_k = settings.FORECAST_ERROR_NOW_K + growth * (
            settings.FORECAST_ERROR_24H_K - settings.FORECAST_ERROR_NOW_K)
        self.wet_bulb_error_k = spread_k * self._similar_neighbours(n)
        self.load_error = settings.FORECAST_ERROR_LOAD * self._similar_neighbours(n)
        self.issued_h = now_h

    def _similar_neighbours(self, n, similarity=0.95):
        """Random series with standard deviation 1 where each value is close to the last."""
        values = np.empty(n)
        values[0] = self.random.normal()
        for i in range(1, n):
            new_part = np.sqrt(1 - similarity**2) * self.random.normal()
            values[i] = similarity * values[i - 1] + new_part
        return values

    def at(self, step):
        """Forecast made at this time step: wet-bulb in C and IT load in kW.

        One value for each period of the plan. The first one is measured.
        """
        now_h = self.hours[step]
        times_h = now_h + PERIOD_TIMES_H
        wet_bulb = np.interp(times_h, self.hours, self.wet_bulb_c)
        load = np.interp(times_h, self.hours, self.it_load_kw)
        if self.with_error:
            if self.issued_h is None or now_h - self.issued_h >= settings.FORECAST_NEW_EVERY_H:
                self._new_forecast(now_h)
            ahead_h = times_h[1:] - self.issued_h
            hours = np.arange(len(self.wet_bulb_error_k))
            wet_bulb[1:] += np.interp(ahead_h, hours, self.wet_bulb_error_k)
            load[1:] *= 1 + np.interp(ahead_h, hours, self.load_error)
        return wet_bulb, load
