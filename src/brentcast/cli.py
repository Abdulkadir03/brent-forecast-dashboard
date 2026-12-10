"""Command line entry point:  brentcast ingest [--source eia|fred|all]   |   brentcast verify"""
from __future__ import annotations

import argparse
import sys

from brentcast.ingestion import eia, fred
from brentcast.ingestion.registry import SERIES


def cmd_ingest(source: str) -> int:
    failures = 0
    for s in SERIES:
        if source != "all" and s.source != source:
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
    """Check that every FRED ID resolves and every EIA route returns rows for its ID."""
    bad = 0
    for s in SERIES:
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


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="brentcast")
    sub = p.add_subparsers(dest="cmd", required=True)
    pi = sub.add_parser("ingest")
    pi.add_argument("--source", choices=["eia", "fred", "all"], default="all")
    sub.add_parser("verify")
    args = p.parse_args(argv)
    return cmd_ingest(args.source) if args.cmd == "ingest" else cmd_verify()


if __name__ == "__main__":
    sys.exit(main())
