"""Rolling-origin backtest, weekly track.

At each origin (Saturday after week-ending Friday W): fit on weekly closes built ONLY from daily rows
with available_date <= origin, forecast H weeks of log prices, and store each horizon's forecast next to
the realised close of week W + h. Output columns:
origin_week, origin, horizon, target_week, model, last_price, forecast, realised, train_n, n_obs_target
"""
from __future__ import annotations

from typing import Callable

import numpy as np
import pandas as pd

from brentcast.backtest import data as D

Model = Callable[[np.ndarray, int, pd.Timestamp], np.ndarray]


def forecast_at_origin(daily: pd.DataFrame, w: pd.Timestamp, models: dict[str, Model],
                       H: int) -> tuple[dict[str, np.ndarray], float, int] | None:
    """Log-price paths per model using only data public at origin_date(w). None if week w has no data."""
    origin = D.origin_date(w)
    hist = D.asof_weekly_closes(daily, origin)
    if hist.empty or hist.index[-1] != pd.Timestamp(w):
        return None
    y = np.log(hist["close"].to_numpy(dtype=float))
    return {name: np.asarray(fn(y, H, origin), dtype=float) for name, fn in models.items()}, \
        float(hist["close"].iloc[-1]), len(y)


def run_weekly(daily: pd.DataFrame, models: dict[str, Model], horizons=(1, 4, 13),
               first_origin="2012-01-06", last_origin=None, progress: bool = True) -> pd.DataFrame:
    H = max(horizons)
    realised = D.realised_weekly(daily)
    rows, origins = [], D.weekly_origins(daily, first_origin, last_origin)
    for i, w in enumerate(origins):
        res = forecast_at_origin(daily, w, models, H)
        if res is None:
            continue
        paths, last_price, n = res
        for h in horizons:
            tw = w + pd.Timedelta(weeks=h)
            if tw not in realised.index:
                continue
            for name, path in paths.items():
                rows.append((w, D.origin_date(w), h, tw, name, last_price, float(np.exp(path[h - 1])),
                             float(realised.loc[tw, "close"]), n, int(realised.loc[tw, "n_obs"])))
        if progress and i % 100 == 0:
            print(f"  origin {w.date()} ({i + 1}/{len(origins)})")
    return pd.DataFrame(rows, columns=["origin_week", "origin", "horizon", "target_week", "model",
                                       "last_price", "forecast", "realised", "train_n", "n_obs_target"])
