"""As-of access: what could we have known on a given date?

Every feature must come through here (or the available_date column) so that a backtest at
origin T only sees observations with available_date <= T.
"""
from __future__ import annotations

import duckdb
import pandas as pd


def asof_snapshot(con: duckdb.DuckDBPyConnection, as_of: str | pd.Timestamp) -> pd.DataFrame:
    """Latest published observation per series as of `as_of` (inclusive)."""
    as_of = pd.Timestamp(as_of).date()
    return con.execute(
        """
        SELECT key, date AS period_date, value, available_date
        FROM (SELECT *, row_number() OVER (PARTITION BY key ORDER BY date DESC) AS rn
              FROM clean.series_long WHERE available_date <= ?)
        WHERE rn = 1 ORDER BY key
        """, [as_of]).df()


def asof_history(con: duckdb.DuckDBPyConnection, key: str, as_of: str | pd.Timestamp) -> pd.DataFrame:
    """Full history of one series using only rows published on or before `as_of`."""
    as_of = pd.Timestamp(as_of).date()
    return con.execute(
        "SELECT date, value, available_date FROM clean.series_long "
        "WHERE key = ? AND available_date <= ? ORDER BY date", [key, as_of]).df()
