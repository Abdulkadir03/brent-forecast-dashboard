"""Baselines. Each model is a callable (y_log, H, origin) -> array of H log-price forecasts,
where y_log is the log of weekly closes known at the origin (oldest first)."""
from __future__ import annotations

import numpy as np


def naive(y: np.ndarray, H: int, origin=None) -> np.ndarray:
    return np.repeat(y[-1], H)


def drift(y: np.ndarray, H: int, origin=None) -> np.ndarray:
    """Random walk with the average weekly log change of the whole training window."""
    mu = (y[-1] - y[0]) / (len(y) - 1)
    return y[-1] + mu * np.arange(1, H + 1)
