"""Scoring: point accuracy vs the naive forecast, Diebold-Mariano test, regime labels.

Errors are in dollars (forecast - realised). 'rel_mae' is the model's MAE divided by the naive MAE on
exactly the same origins and horizon (the textbook MASE scales by in-sample naive error instead).
Direction is judged against the price at the origin; the naive forecast has no direction.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

EPISODES = {"covid_2020": ("2020-03-01", "2020-06-30"), "ukraine_2022": ("2022-02-24", "2022-07-31")}


def add_errors(fc: pd.DataFrame) -> pd.DataFrame:
    fc = fc.dropna(subset=["forecast"]).copy()
    fc["err"] = fc["forecast"] - fc["realised"]
    nv = fc[fc["model"] == "naive"].set_index(["origin_week", "horizon"])["err"].rename("err_naive")
    fc = fc.join(nv, on=["origin_week", "horizon"]).dropna(subset=["err_naive"])
    move_f, move_r = fc["forecast"] - fc["last_price"], fc["realised"] - fc["last_price"]
    flat = np.isclose(move_f, 0.0, atol=1e-6) | np.isclose(move_r, 0.0, atol=1e-6)   # exp(log(x)) rounding
    fc["hit"] = np.where(flat, np.nan, (np.sign(move_f) == np.sign(move_r)).astype(float))
    return fc


def _summ(g: pd.DataFrame) -> pd.Series:
    mae, mae0 = g["err"].abs().mean(), g["err_naive"].abs().mean()
    rmse, rmse0 = np.sqrt((g["err"] ** 2).mean()), np.sqrt((g["err_naive"] ** 2).mean())
    return pd.Series({"n": len(g), "mae": mae, "rmse": rmse, "rel_mae": mae / mae0,
                      "rel_rmse": rmse / rmse0, "direction_hit": g["hit"].mean()})


def score(fc: pd.DataFrame, by: tuple[str, ...] = ("model", "horizon")) -> pd.DataFrame:
    """Point-accuracy table. Add a column such as 'regime' or 'episode' to `by` for slices."""
    return add_errors(fc).groupby(list(by))[["err", "err_naive", "hit"]].apply(_summ).reset_index()


def dm_test(err_model, err_bench, h: int, loss: str = "squared") -> dict:
    """Diebold-Mariano with Harvey-Leybourne-Newbold small-sample correction.

    d = loss(benchmark) - loss(model); positive mean means the model is more accurate. Overlapping
    h-step errors are handled with a rectangular HAC window of h-1 lags. For nested models (ARIMA
    nests the random walk) the test is conservative; read it as indicative.
    """
    e1, e0 = np.asarray(err_model, float), np.asarray(err_bench, float)
    d = (e0 ** 2 - e1 ** 2) if loss == "squared" else (np.abs(e0) - np.abs(e1))
    n = len(d)
    dc = d - d.mean()
    var = dc @ dc / n + 2 * sum(dc[k:] @ dc[:-k] / n for k in range(1, h))
    if n < 3 * h or var <= 0:
        return {"n": n, "mean_diff": float(d.mean()), "dm_stat": np.nan, "p_value": np.nan}
    stat = d.mean() / np.sqrt(var / n) * np.sqrt((n + 1 - 2 * h + h * (h - 1) / n) / n)
    return {"n": n, "mean_diff": float(d.mean()), "dm_stat": float(stat),
            "p_value": float(2 * stats.t.sf(abs(stat), n - 1))}


def dm_table(fc: pd.DataFrame, loss: str = "squared", by_extra: tuple[str, ...] = ()) -> pd.DataFrame:
    fc = add_errors(fc).sort_values("origin_week")
    rows = []
    for keys, g in fc[fc["model"] != "naive"].groupby(["model", "horizon", *by_extra]):
        r = dm_test(g["err"], g["err_naive"], int(keys[1]), loss)
        rows.append({"model": keys[0], "horizon": keys[1], **dict(zip(by_extra, keys[2:])), **r})
    return pd.DataFrame(rows)


def add_regimes(fc: pd.DataFrame, daily: pd.DataFrame, q: float = 0.75, min_history: int = 252) -> pd.DataFrame:
    """regime: 'volatile' if 21-day vol known at the origin exceeds the q-quantile of vol up to then
    (expanding, no hindsight); NaN until min_history observations. episode: by TARGET week."""
    d = daily.sort_values("date").copy()
    d["vol"] = np.log(d["brent"]).diff().rolling(21).std()
    d["thr"] = d["vol"].expanding(min_periods=min_history).quantile(q)
    ref = d.dropna(subset=["thr"])[["available_date", "vol", "thr"]].sort_values("available_date")
    out = pd.merge_asof(fc.sort_values("origin"), ref, left_on="origin", right_on="available_date")
    out["regime"] = np.where(out["vol"].isna(), None, np.where(out["vol"] > out["thr"], "volatile", "calm"))
    out["episode"] = "other"
    for name, (a, b) in EPISODES.items():
        out.loc[out["target_week"].between(pd.Timestamp(a), pd.Timestamp(b)), "episode"] = name
    return out.drop(columns=["available_date", "vol", "thr"]).sort_values(["origin_week", "horizon", "model"]).reset_index(drop=True)
