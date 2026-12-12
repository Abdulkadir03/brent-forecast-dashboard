"""Automated data checks: continuity, duplicates, range sanity, future dates.

Each check returns a list of human-readable problems (empty list = pass), so the CLI,
notebook and tests can all reuse them.
"""
from __future__ import annotations

import pandas as pd

# Plausible bounds per series; Brent should never be negative (WTI was, in April 2020).
RANGES = {
    "RBRTE": (5, 200), "DCOILBRENTEU": (5, 200),
    "RWTC": (-50, 200), "DCOILWTICO": (-50, 200),
    "US_TOTAL": (100, 2600), "US_OIL": (30, 2200),   # weekly US rig counts (2020 low was ~244)
}


def check_duplicates(df: pd.DataFrame) -> list[str]:
    n = int(df["date"].duplicated().sum())
    return [f"{n} duplicate dates"] if n else []


def check_future_dates(df: pd.DataFrame, today: pd.Timestamp | None = None) -> list[str]:
    today = today or pd.Timestamp.today().normalize()
    n = int((df["date"] > today).sum())
    return [f"{n} dates in the future"] if n else []


def check_range(df: pd.DataFrame, series_id: str) -> list[str]:
    if series_id not in RANGES:
        return []
    lo, hi = RANGES[series_id]
    bad = df["value"].dropna()
    n = int(((bad < lo) | (bad > hi)).sum())
    return [f"{n} values outside [{lo}, {hi}]"] if n else []


def check_continuity(df: pd.DataFrame, max_gap_days: int) -> list[str]:
    """Flag gaps between consecutive dates larger than max_gap_days.

    Use ~5 for daily business series (long weekends are 4), ~8 weekly, ~35 monthly.
    """
    gaps = df["date"].sort_values().diff().dt.days
    n = int((gaps > max_gap_days).sum())
    return [f"{n} gaps longer than {max_gap_days} days"] if n else []


def run_all(df: pd.DataFrame, series_id: str, max_gap_days: int) -> list[str]:
    return (check_duplicates(df) + check_future_dates(df)
            + check_range(df, series_id) + check_continuity(df, max_gap_days))
