"""FRED ingestion (series/observations + series metadata).

FRED stores missing observations as "." - we convert them to NaN and keep them (no filling here).
Register a key at https://fred.stlouisfed.org/docs/api/api_key.html
"""
from __future__ import annotations

import pandas as pd

from brentcast.ingestion.common import check_shape, get_key, make_session, save_raw
from brentcast.ingestion.registry import Series

BASE = "https://api.stlouisfed.org/fred"


def fetch_metadata(series_id: str) -> dict:
    """Title, units, frequency, last_updated and notes - used for the licence/audit log."""
    r = make_session().get(
        f"{BASE}/series",
        params={"series_id": series_id, "api_key": get_key("FRED_API_KEY"), "file_type": "json"},
        timeout=30,
    )
    r.raise_for_status()
    return r.json()["seriess"][0]


def fetch_series(series_id: str) -> pd.DataFrame:
    r = make_session().get(
        f"{BASE}/series/observations",
        params={"series_id": series_id, "api_key": get_key("FRED_API_KEY"), "file_type": "json"},
        timeout=60,
    )
    r.raise_for_status()
    obs = r.json().get("observations")
    if not obs:
        raise RuntimeError(f"FRED returned no observations for {series_id}")
    df = pd.DataFrame(obs)[["date", "value"]]
    df["date"] = pd.to_datetime(df["date"])
    df["value"] = pd.to_numeric(df["value"], errors="coerce")  # "." -> NaN
    return df.sort_values("date").reset_index(drop=True)


def ingest(s: Series) -> tuple[str, bool]:
    df = fetch_series(s.series_id)
    check_shape(df, s.series_id)
    meta = fetch_metadata(s.series_id)
    path, written = save_raw(
        "fred", s.series_id, df,
        url=f"{BASE}/series/observations?series_id={s.series_id}",
        extra_meta={"title": meta.get("title"), "units": meta.get("units"),
                    "frequency": meta.get("frequency_short"),
                    "fred_last_updated": meta.get("last_updated"),
                    "notes_excerpt": (meta.get("notes") or "")[:500]},
    )
    return str(path), written
