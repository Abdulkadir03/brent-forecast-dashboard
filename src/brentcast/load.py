"""Build the DuckDB database: raw -> clean -> features.

raw      one table per series, exactly what was downloaded (plus provenance columns)
clean    series_long (all series, NaN dropped, with available_date), daily Brent/WTI,
         weekly and monthly Brent aggregated from OBSERVED days only
features Brent returns and rolling volatility, Brent-WTI spread

Rules (from the audit):
- EIA Brent (RBRTE) is the target; FRED is a cross-check only.
- No forward-filling anywhere. Weekly/monthly figures are built from observed days and carry n_obs.
- Every row has an available_date = when we assume it was published (see registry lag_days).
- Hard problems (duplicate dates, future dates, out-of-range prices) stop the build.
"""
from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pandas as pd

from brentcast import validation as v
from brentcast.ingestion.common import latest_raw
from brentcast.ingestion.registry import SERIES, Series, public_keys
from brentcast.paths import PROCESSED


class BuildError(RuntimeError):
    pass


def available_dates(dates: pd.Series, s: Series) -> pd.Series:
    """Date on which each observation is assumed to be public."""
    d = pd.to_datetime(dates)
    if s.freq == "monthly":
        base = d + pd.offsets.MonthEnd(0)       # FRED stamps the 1st; reference period ends at month end
    else:
        base = d                                 # daily date, or weekly week-ending Friday
    return (base + pd.Timedelta(days=s.lag_days)).dt.normalize()


def hard_checks(frames: dict[str, pd.DataFrame], today: pd.Timestamp | None = None) -> None:
    problems = []
    for s in SERIES:
        if s.key not in frames:
            continue
        df = frames[s.key].dropna(subset=["value"])
        for p in v.check_duplicates(df) + v.check_future_dates(df, today) + v.check_range(df, s.series_id):
            problems.append(f"{s.key} ({s.series_id}): {p}")
    if problems:
        raise BuildError("Hard validation failures:\n  " + "\n  ".join(problems))


def build_series_long(frames: dict[str, pd.DataFrame]) -> pd.DataFrame:
    parts = []
    for s in SERIES:
        if s.key not in frames:
            continue
        df = frames[s.key].dropna(subset=["value"]).copy()
        df["key"], df["series_id"], df["source"], df["freq"] = s.key, s.series_id, s.source, s.freq
        df["available_date"] = available_dates(df["date"], s)
        parts.append(df[["key", "series_id", "source", "freq", "date", "value", "available_date"]])
    if not parts:
        raise BuildError("No series to load.")
    return pd.concat(parts, ignore_index=True).sort_values(["key", "date"]).reset_index(drop=True)


CLEAN_SQL = """
CREATE OR REPLACE TABLE clean.brent_daily AS
SELECT date, value AS brent, available_date
FROM clean.series_long WHERE key = 'brent_eia' ORDER BY date;

CREATE OR REPLACE TABLE clean.wti_daily AS
SELECT date, value AS wti, (value <= 0) AS non_positive_price, available_date
FROM clean.series_long WHERE key = 'wti_eia' ORDER BY date;

-- Weekly (week ending Friday) from observed days only; n_obs shows holiday-short weeks
CREATE OR REPLACE TABLE clean.brent_weekly AS
SELECT CAST(date_trunc('week', date) + INTERVAL 4 DAY AS DATE) AS week_ending,
       avg(brent) AS mean_price, arg_max(brent, date) AS last_price,
       count(*) AS n_obs, max(available_date) AS available_date
FROM clean.brent_daily GROUP BY 1 ORDER BY 1;

CREATE OR REPLACE TABLE clean.brent_monthly AS
SELECT CAST(date_trunc('month', date) AS DATE) AS month_start,
       avg(brent) AS mean_price, arg_max(brent, date) AS last_price,
       count(*) AS n_obs, max(available_date) AS available_date
FROM clean.brent_daily GROUP BY 1 ORDER BY 1;

-- Audit view: EIA vs FRED Brent on dates where both have a price
CREATE OR REPLACE VIEW clean.brent_xcheck AS
SELECT e.date, e.value AS eia, f.value AS fred, e.value - f.value AS diff
FROM clean.series_long e JOIN clean.series_long f ON e.date = f.date
WHERE e.key = 'brent_eia' AND f.key = 'brent_fred';
"""

FEATURES_SQL = """
CREATE OR REPLACE VIEW features.brent_returns AS
WITH r AS (
  SELECT date, brent, available_date, ln(brent / lag(brent) OVER (ORDER BY date)) AS log_ret
  FROM clean.brent_daily)
SELECT date, brent, log_ret,
       stddev_samp(log_ret) OVER (ORDER BY date ROWS BETWEEN 20 PRECEDING AND CURRENT ROW) AS vol_21d,
       available_date
FROM r;

-- WTI can be negative (April 2020); the spread is kept but flagged
CREATE OR REPLACE VIEW features.brent_wti_spread AS
SELECT b.date, b.brent, w.wti, b.brent - w.wti AS spread, w.non_positive_price,
       greatest(b.available_date, w.available_date) AS available_date
FROM clean.brent_daily b JOIN clean.wti_daily w USING (date);
"""


def build_from_frames(con: duckdb.DuckDBPyConnection, frames: dict[str, pd.DataFrame],
                      provenance: dict[str, dict] | None = None,
                      today: pd.Timestamp | None = None) -> dict[str, int]:
    hard_checks(frames, today)
    provenance = provenance or {}
    for schema in ("raw", "clean", "features"):
        con.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")

    for key, df in frames.items():
        p = provenance.get(key, {})
        raw = df.copy()
        raw["source_file"] = p.get("file", "")
        raw["retrieved_at_utc"] = p.get("retrieved_at_utc", "")
        con.register("tmp_raw", raw)
        con.execute(f"CREATE OR REPLACE TABLE raw.{key} AS SELECT * FROM tmp_raw")
        con.unregister("tmp_raw")

    long_df = build_series_long(frames)
    con.register("tmp_long", long_df)
    con.execute("CREATE OR REPLACE TABLE clean.series_long AS SELECT * FROM tmp_long")
    con.unregister("tmp_long")

    # Public view: only series whose licence allows public display or export (registry `public`).
    # The public dashboard and any published export must read from here, never from clean.*.
    con.execute("CREATE SCHEMA IF NOT EXISTS public")
    keys = ", ".join("'" + k + "'" for k in public_keys())
    con.execute("CREATE OR REPLACE VIEW public.series_long AS "
                f"SELECT * FROM clean.series_long WHERE key IN ({keys})")

    if "brent_eia" in frames and "wti_eia" in frames:
        con.execute(CLEAN_SQL)
        con.execute(FEATURES_SQL)
    return {t: con.execute(f"SELECT count(*) FROM {t}").fetchall()[0][0]
            for t in ["clean.series_long"] + (["clean.brent_daily", "clean.brent_weekly",
                                                "clean.brent_monthly"] if "brent_eia" in frames else [])}


def read_latest_frames() -> tuple[dict[str, pd.DataFrame], dict[str, dict]]:
    frames, prov = {}, {}
    for s in SERIES:
        if s.source == "manual":
            from brentcast.ingestion import rigcount
            df = rigcount.load_series(s.key)
            if df is None:
                print(f"  (skipping {s.key}: no registered file; run `brentcast register`)")
            else:
                frames[s.key] = df
                prov[s.key] = {"file": "baker_hughes_manual", "retrieved_at_utc": ""}
            continue
        path = latest_raw(s.source, s.series_id)
        if path is None:
            print(f"  (skipping {s.key}: no raw file; run `brentcast ingest`)")
            continue
        frames[s.key] = pd.read_csv(path, parse_dates=["date"])
        meta_path = path.with_suffix(".meta.json")
        meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
        prov[s.key] = {"file": path.name, "retrieved_at_utc": meta.get("retrieved_at_utc", "")}
    return frames, prov


def build(db_path: Path | None = None) -> dict[str, int]:
    db_path = db_path or PROCESSED / "brent.duckdb"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    frames, prov = read_latest_frames()
    if "brent_eia" not in frames:
        raise BuildError("Brent (EIA) raw file missing. Run `brentcast ingest` first.")
    con = duckdb.connect(str(db_path))
    try:
        counts = build_from_frames(con, frames, prov)
        from brentcast.ingestion import steo
        vint = steo.load_all()
        if vint is not None and len(vint):
            con.register("tmp_steo", vint)
            con.execute("CREATE OR REPLACE TABLE clean.steo_brent AS SELECT * FROM tmp_steo")
            con.unregister("tmp_steo")
            counts["clean.steo_brent"] = len(vint)
        return counts
    finally:
        con.close()
