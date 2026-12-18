"""As-of data access for the backtest.

Rules (agreed for Week 2):
- Weekly track: origin = the Saturday after the week-ending Friday. A fit at origin T sees only
  daily rows with available_date <= T.
- A target period counts as realised only when it is COMPLETE: weeks whose Friday is on or before
  the last observed date, months once a later month has started.
- Nothing is forward-filled. Holiday weeks keep their last observed price and carry n_obs.
"""
from __future__ import annotations

import duckdb
import pandas as pd


def load_daily(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    df = con.execute("SELECT date, brent, available_date FROM clean.brent_daily ORDER BY date").df()
    df["date"] = pd.to_datetime(df["date"])
    df["available_date"] = pd.to_datetime(df["available_date"])
    return df


def week_ending(dates: pd.Series) -> pd.Series:
    """Friday of the Monday-to-Sunday week (same rule as clean.brent_weekly)."""
    d = pd.to_datetime(dates)
    return (d - pd.to_timedelta(d.dt.day_of_week, unit="D") + pd.Timedelta(days=4)).dt.normalize()


def weekly_closes(daily: pd.DataFrame) -> pd.DataFrame:
    """One row per week: close (last observed price), last_date, n_obs. Index = week_ending."""
    d = daily.assign(week_ending=week_ending(daily["date"]))
    g = d.groupby("week_ending")
    out = pd.DataFrame({"close": g["brent"].last(), "last_date": g["date"].last(), "n_obs": g["brent"].size()})
    return out


def asof_daily(daily: pd.DataFrame, origin: pd.Timestamp) -> pd.DataFrame:
    return daily[daily["available_date"] <= pd.Timestamp(origin)]


def asof_weekly_closes(daily: pd.DataFrame, origin: pd.Timestamp) -> pd.DataFrame:
    return weekly_closes(asof_daily(daily, origin))


def realised_weekly(daily: pd.DataFrame) -> pd.DataFrame:
    """Completed weeks only (week_ending <= last observed date)."""
    wk = weekly_closes(daily)
    return wk[wk.index <= daily["date"].max()]


def realised_monthly(daily: pd.DataFrame) -> pd.DataFrame:
    """Calendar-month mean of observed days; only months followed by a later observation."""
    d = daily.assign(month_start=daily["date"].dt.to_period("M").dt.to_timestamp())
    g = d.groupby("month_start")
    out = pd.DataFrame({"mean_price": g["brent"].mean(), "n_obs": g["brent"].size()})
    next_start = out.index + pd.offsets.MonthBegin(1)
    return out[next_start <= daily["date"].max()]


def weekly_origins(daily: pd.DataFrame, first: str | pd.Timestamp,
                   last: str | pd.Timestamp | None = None) -> list[pd.Timestamp]:
    """Week-ending Fridays W in [first, last] for which the week is complete."""
    wk = realised_weekly(daily).index
    lo = pd.Timestamp(first)
    hi = pd.Timestamp(last) if last is not None else wk.max()
    return [w for w in wk if lo <= w <= hi]


def origin_date(w: pd.Timestamp) -> pd.Timestamp:
    """Information cut-off for week ending w: the Saturday after, so Friday's price (+1 day) is in."""
    return pd.Timestamp(w) + pd.Timedelta(days=1)
