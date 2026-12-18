"""ETS and ARIMA on log weekly closes (statsmodels).

Model choice uses information criteria on the data available at the origin only:
- ETS: AIC choice between simple smoothing and damped additive trend, refit every origin.
- ARIMA: order chosen by AIC from a small fixed set, re-chosen once per calendar year (at the first
  origin of the year), parameters refit every origin. No order is ever picked on later data.
"""
from __future__ import annotations

import warnings

import numpy as np

ARIMA_ORDERS = [(1, 1, 0), (0, 1, 1), (1, 1, 1), (2, 1, 1)]


def ets(y: np.ndarray, H: int, origin=None) -> np.ndarray:
    from statsmodels.tsa.exponential_smoothing.ets import ETSModel
    best, best_aic = None, np.inf
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        for trend, damped in ((None, False), ("add", True)):
            try:
                res = ETSModel(y, error="add", trend=trend, damped_trend=damped).fit(disp=False)
            except Exception:
                continue
            if np.isfinite(res.aic) and res.aic < best_aic:
                best, best_aic = res, res.aic
    if best is None:
        return np.full(H, np.nan)
    return np.asarray(best.forecast(H), dtype=float)


class Arima:
    """Callable model with a per-year order cache (state lives on the instance)."""

    def __init__(self, orders=ARIMA_ORDERS):
        self.orders, self._order_by_year = orders, {}

    def _fit(self, y, order):
        from statsmodels.tsa.arima.model import ARIMA
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ARIMA(y, order=order).fit()

    def __call__(self, y: np.ndarray, H: int, origin=None) -> np.ndarray:
        year = origin.year if origin is not None else None
        if year not in self._order_by_year:
            fits = []
            for o in self.orders:
                try:
                    fits.append((self._fit(y, o).aic, o))
                except Exception:
                    pass
            self._order_by_year[year] = min(fits)[1] if fits else self.orders[0]
        try:
            return np.asarray(self._fit(y, self._order_by_year[year]).forecast(H), dtype=float)
        except Exception:
            return np.full(H, np.nan)


def default_models() -> dict:
    from brentcast.models import baselines
    return {"naive": baselines.naive, "drift": baselines.drift, "ets": ets, "arima": Arima()}
