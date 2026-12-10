"""EIA API v2 ingestion.

Endpoint pattern: https://api.eia.gov/v2/<route>/data/?api_key=...&frequency=...&data[0]=value
                  &facets[series][]=<ID>&sort[0][column]=period&sort[0][direction]=asc
Responses are capped at 5000 rows, so we page with offset.
Register a key at https://www.eia.gov/opendata/
"""
from __future__ import annotations

import pandas as pd

from brentcast.ingestion.common import SchemaError, check_shape, get_key, make_session, save_raw
from brentcast.ingestion.registry import Series

BASE = "https://api.eia.gov/v2"
PAGE = 5000
FREQ = {"daily": "daily", "weekly": "weekly", "monthly": "monthly"}


def fetch_series(route: str, series_id: str, freq: str) -> pd.DataFrame:
    sess, key = make_session(), get_key("EIA_API_KEY")
    rows, offset = [], 0
    while True:
        params = {
            "api_key": key,
            "frequency": FREQ[freq],
            "data[0]": "value",
            "facets[series][]": series_id,
            "sort[0][column]": "period",
            "sort[0][direction]": "asc",
            "offset": offset,
            "length": PAGE,
        }
        r = sess.get(f"{BASE}/{route}/data/", params=params, timeout=60)
        r.raise_for_status()
        resp = r.json().get("response", {})
        batch = resp.get("data", [])
        rows.extend(batch)
        total = int(resp.get("total", len(rows)))
        offset += PAGE
        if offset >= total or not batch:
            break
    if not rows:
        raise SchemaError(f"EIA returned no rows for {series_id} on route {route}. "
                          "Check the route and series ID (run `brentcast verify`).")
    df = pd.DataFrame(rows)
    missing = {"period", "value"} - set(df.columns)
    if missing:
        raise SchemaError(f"{series_id}: EIA response missing columns {missing}")
    out = pd.DataFrame({"date": pd.to_datetime(df["period"]),
                        "value": pd.to_numeric(df["value"], errors="coerce").astype(float)})
    return out.sort_values("date").reset_index(drop=True)


def route_facets(route: str) -> dict:
    """Route metadata (available frequencies, data columns). Handy for verifying a route."""
    r = make_session().get(f"{BASE}/{route}/", params={"api_key": get_key("EIA_API_KEY")},
                           timeout=30)
    r.raise_for_status()
    return r.json().get("response", {})


def ingest(s: Series) -> tuple[str, bool]:
    df = fetch_series(s.route, s.series_id, s.freq)
    check_shape(df, s.series_id)
    path, written = save_raw(
        "eia", s.series_id, df,
        url=f"{BASE}/{s.route}/data/?facets[series][]={s.series_id}&frequency={s.freq}",
        extra_meta={"route": s.route},
    )
    return str(path), written
