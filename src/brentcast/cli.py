"""Command line entry point.

  brentcast verify                       check every series ID / route
  brentcast ingest [--source ...]        download API series to data/raw/
  brentcast build                        raw -> clean -> features in data/processed/brent.duckdb
  brentcast register KEY FILE --url URL  store a manually downloaded file (rig count, STEO, ...)
  brentcast steo-fetch [--start YYYY-MM] download past STEO editions to data/raw/manual/steo/
  brentcast steo-check                   compare STEO history to EIA daily Brent (run after build)
  brentcast steo-inspect FILE            show sheets and Brent rows of one STEO file
  brentcast backtest-weekly [--first D]  rolling-origin weekly backtest -> data/processed/forecasts_weekly.parquet
"""
from __future__ import annotations

import argparse
import sys

from brentcast.ingestion import eia, fred
from brentcast.ingestion.registry import SERIES


def cmd_ingest(source: str) -> int:
    failures = 0
    for s in SERIES:
        if s.source == "manual" or (source != "all" and s.source != source):
            continue
        try:
            mod = eia if s.source == "eia" else fred
            path, written = mod.ingest(s)
            print(f"[{'NEW ' if written else 'SAME'}] {s.key:<14} {s.series_id:<14} {path}")
        except Exception as exc:  # fail loudly per series, but keep going so we see all problems
            failures += 1
            print(f"[FAIL] {s.key:<14} {s.series_id:<14} {type(exc).__name__}: {exc}")
    return 1 if failures else 0


def cmd_verify() -> int:
    bad = 0
    for s in SERIES:
        if s.source == "manual":
            continue
        try:
            if s.source == "fred":
                m = fred.fetch_metadata(s.series_id)
                print(f"[OK] FRED {s.series_id:<14} {m['title']} | {m['units']} | {m['frequency_short']}")
            else:
                df = eia.fetch_series(s.route, s.series_id, s.freq)
                print(f"[OK] EIA  {s.series_id:<14} {len(df)} rows, {df['date'].min().date()} to {df['date'].max().date()}")
        except Exception as exc:
            bad += 1
            print(f"[BAD] {s.source.upper()} {s.series_id}: {type(exc).__name__}: {exc}")
    return 1 if bad else 0


def cmd_build() -> int:
    from brentcast.load import BuildError, build
    try:
        counts = build()
    except BuildError as exc:
        print(f"[BUILD FAILED] {exc}")
        return 1
    for table, n in counts.items():
        print(f"[OK] {table:<24} {n:>8} rows")
    return 0


def cmd_register(key: str, path: str, url: str, note: str) -> int:
    from brentcast.ingestion.files import register_file
    dest, written = register_file(key, path, url, note)
    print(f"[{'NEW ' if written else 'SAME'}] {key} -> {dest}")
    return 0


def cmd_steo_fetch(start: str, end: str | None) -> int:
    from datetime import date
    from brentcast.ingestion import steo
    end_ym = steo.parse_ym(end) if end else (date.today().year, date.today().month)
    for name, status in steo.fetch(steo.parse_ym(start), end_ym):
        print(f"[{status:<7}] {name}")
    return 0


def cmd_steo_inspect(path: str) -> int:
    from brentcast.ingestion import steo
    print(steo.inspect(path))
    return 0


def cmd_steo_check() -> int:
    import duckdb
    from brentcast.ingestion import steo
    from brentcast.paths import PROCESSED
    con = duckdb.connect(str(PROCESSED / "brent.duckdb"), read_only=True)
    vint = con.execute("SELECT * FROM clean.steo_brent").df()
    monthly = con.execute("SELECT month_start, mean_price FROM clean.brent_monthly").df()
    both, s = steo.compare_history(vint, monthly)
    print(f"Editions parsed: {vint['edition'].nunique()} | months compared (latest edition, history): "
          f"{s['months_compared']} | max abs diff vs EIA daily mean: {s['max_abs_diff']:.3f} | "
          f"months differing by >0.5: {s['months_over_tol']}")
    if s["months_over_tol"]:
        print(both[both["diff"].abs() > 0.5].to_string(index=False))
    return 0


def cmd_backtest_weekly(first: str, last: str | None) -> int:
    import duckdb
    from brentcast.backtest import data as D
    from brentcast.backtest.engine import run_weekly
    from brentcast.models.ets_arima import default_models
    from brentcast.paths import PROCESSED
    con = duckdb.connect(str(PROCESSED / "brent.duckdb"), read_only=True)
    daily = D.load_daily(con)
    fc = run_weekly(daily, default_models(), first_origin=first, last_origin=last)
    out = PROCESSED / "forecasts_weekly.parquet"
    fc.to_parquet(out, index=False)
    print(f"[OK] {len(fc)} forecasts, {fc['origin_week'].nunique()} origins -> {out}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="brentcast")
    sub = p.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("ingest")
    pi.add_argument("--source", choices=["eia", "fred", "all"], default="all")
    sub.add_parser("verify")
    sub.add_parser("build")
    pr = sub.add_parser("register")
    pr.add_argument("key")
    pr.add_argument("file")
    pr.add_argument("--url", required=True, help="page the file was downloaded from")
    pr.add_argument("--note", default="")
    ps = sub.add_parser("steo-fetch", help="download past STEO editions from EIA")
    ps.add_argument("--start", default="2019-01", help="first edition, YYYY-MM")
    ps.add_argument("--end", default=None, help="last edition, YYYY-MM (default: this month)")
    sub.add_parser("steo-check", help="compare STEO history with EIA daily Brent (after `build`)")
    pn = sub.add_parser("steo-inspect", help="print sheet names and Brent rows of a STEO file")
    pn.add_argument("file")
    pb = sub.add_parser("backtest-weekly", help="weekly rolling-origin backtest (naive, drift, ETS, ARIMA)")
    pb.add_argument("--first", default="2012-01-06", help="first origin week-ending Friday")
    pb.add_argument("--last", default=None)
    a = p.parse_args(argv)
    if a.cmd == "ingest":
        return cmd_ingest(a.source)
    if a.cmd == "verify":
        return cmd_verify()
    if a.cmd == "build":
        return cmd_build()
    if a.cmd == "steo-fetch":
        return cmd_steo_fetch(a.start, a.end)
    if a.cmd == "steo-check":
        return cmd_steo_check()
    if a.cmd == "backtest-weekly":
        return cmd_backtest_weekly(a.first, a.last)
    if a.cmd == "steo-inspect":
        return cmd_steo_inspect(a.file)
    return cmd_register(a.key, a.file, a.url, a.note)


if __name__ == "__main__":
    sys.exit(main())
