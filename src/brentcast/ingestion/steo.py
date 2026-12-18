"""EIA Short-Term Energy Outlook: download past editions (vintages) and inspect their layout.

Past editions are published as Excel files named <mon><yy>_base.xlsx (xls before 2013), e.g.
https://www.eia.gov/outlooks/steo/archives/oct26_base.xlsx  (pattern read from EIA's archive page).
Files are saved unchanged to data/raw/manual/steo/. Re-running skips files already downloaded.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

from brentcast.ingestion.files import MANUAL

BASE = "https://www.eia.gov/outlooks/steo/archives"
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
STEO_DIR = MANUAL / "steo"


def parse_ym(s: str) -> tuple[int, int]:
    y, m = s.split("-")
    return int(y), int(m)


def edition_names(start: tuple[int, int], end: tuple[int, int]) -> list[str]:
    out, (y, m) = [], start
    while (y, m) <= end:
        out.append(f"{MONTHS[m - 1]}{y % 100:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def url_for(name: str) -> str:
    year = 2000 + int(name[3:])
    return f"{BASE}/{name}_base.{'xlsx' if year >= 2013 else 'xls'}"


def fetch(start: tuple[int, int], end: tuple[int, int], pause: float = 1.0,
          session=None) -> list[tuple[str, str]]:
    sess = session or requests.Session()
    sess.headers.update({"User-Agent": "brentcast portfolio project (non-commercial research)"})
    STEO_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    for name in edition_names(start, end):
        url = url_for(name)
        dest = STEO_DIR / f"{name}_base{Path(url).suffix}"
        if dest.exists():
            results.append((name, "SAME"))
            continue
        r = sess.get(url, timeout=60)
        if r.status_code == 404:
            results.append((name, "MISSING"))
        elif r.status_code != 200:
            results.append((name, f"HTTP {r.status_code}"))
        else:
            dest.write_bytes(r.content)
            dest.with_suffix(".meta.json").write_text(json.dumps({
                "edition": name, "url": url, "bytes": len(r.content),
                "sha256": hashlib.sha256(r.content).hexdigest(),
                "retrieved_at_utc": datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")}, indent=2))
            results.append((name, "NEW"))
            time.sleep(pause)
    return results


def inspect(path: str | Path, max_rows: int = 150) -> str:
    """Text report: sheet names, every cell mentioning Brent (col A to C), top-left of that sheet,
    and the first rows of the 'Dates' sheet. Paste the output back so the parser can be written."""
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    lines = [f"File: {Path(path).name}", f"Sheets: {wb.sheetnames}"]
    brent_sheets = []
    for ws in wb.worksheets:
        for r, row in enumerate(ws.iter_rows(min_row=1, max_row=max_rows, max_col=3, values_only=True), 1):
            if any(isinstance(c, str) and "brent" in c.lower() for c in row):
                lines.append(f"BRENT  sheet={ws.title!r} row={r} A={row[0]!r} B={row[1]!r} C={row[2]!r}")
                if ws.title not in brent_sheets:
                    brent_sheets.append(ws.title)
    for title in brent_sheets[:1] + (["Dates"] if "Dates" in wb.sheetnames else []):
        lines.append(f"--- top-left of {title!r} (rows 1-6, columns 1-10) ---")
        for row in wb[title].iter_rows(min_row=1, max_row=6, max_col=10, values_only=True):
            lines.append(str(row))
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------
# Parsing: Brent spot average (series BREPUUS) from sheet "2tab" (Table 2, Energy Prices)
# Layout seen in dec26_base.xlsx: A3 "Forecast date:", A4 the release date; row 3 holds the year
# (merged over its months), row 4 the month names; series ID in column A, label in column B.
# ---------------------------------------------------------------------------------------------
BRENT_ID = "BREPUUS"
SHEET = "2tab"


def _is_month_cell(c) -> bool:
    from datetime import datetime as dt
    return isinstance(c, dt) or (isinstance(c, str) and c.strip()[:3].lower() in MONTHS
                                 and len(c.strip()) <= 9)


def _release_date(cell):
    import pandas as pd
    if hasattr(cell, "year"):
        return pd.Timestamp(cell).normalize()
    s = str(cell).strip()
    if "," in s and s.split(",")[0].strip().isalpha():     # "Thursday, December 3, 2026"
        s = s.split(",", 1)[1].strip()
    return pd.Timestamp(s).normalize()


_DATE_RE = re.compile(r"([A-Za-z]{3,})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})")
_WEEKDAY_RE = re.compile(r"\b(mon|tues|wednes|thurs|fri|satur|sun)day\b", re.I)
_LABEL_RE = re.compile(r"forecast date|release date|released", re.I)


def _find_release_date(rows):
    """Release date printed near the top of the sheet, or None.

    Looks at every cell in the first 12 rows. Accepts "Thursday, December 3, 2026" style text
    (month matched on its first three letters, so EIA typos like 'Augutst' still work) when it
    has a weekday name or sits next to a 'Forecast date' / 'Release date' label, and real date
    cells under such a label."""
    import pandas as pd

    def near_label(i, j):
        cells = [rows[i][j]]
        if j > 0:
            cells.append(rows[i][j - 1])
        if i > 0:
            cells.append(rows[i - 1][j])
        return any(isinstance(c, str) and _LABEL_RE.search(c) for c in cells)

    for i, r in enumerate(rows[:12]):
        for j, c in enumerate(r):
            try:
                if hasattr(c, "year") and hasattr(c, "month") and near_label(i, j):
                    return pd.Timestamp(c).normalize()
                if isinstance(c, str):
                    m = _DATE_RE.search(c)
                    if m and m.group(1)[:3].lower() in MONTHS and (_WEEKDAY_RE.search(c) or near_label(i, j)):
                        return pd.Timestamp(int(m.group(3)), MONTHS.index(m.group(1)[:3].lower()) + 1,
                                            int(m.group(2)))
            except (ValueError, TypeError):
                continue
    return None


def _publication_date(forecast_date):
    """STEO is released on the Tuesday AFTER the forecast date printed in the file.

    Evidence: dec26 file says 'Forecast date: Thursday, December 3, 2026' while EIA's site lists
    the December STEO as published Dec 08, 2026 (a Tuesday). Using the forecast date as the
    availability date would let a backtest see each edition about 5 days early."""
    days = (1 - forecast_date.weekday()) % 7 or 7
    return forecast_date + pd.Timedelta(days=days)


def _first_thursday(month_start):
    """First Thursday of the month; in January a Thursday on the 1st or 2nd is skipped (holiday
    delay, seen in jan25 and jan26)."""
    d = month_start + pd.Timedelta(days=(3 - month_start.weekday()) % 7)
    return d + pd.Timedelta(days=7) if (month_start.month == 1 and d.day <= 2) else d


def parse_brent_edition(path):
    """Brent monthly values from one STEO edition: edition, release_date, month_start, brent,
    is_forecast, horizon_months, available_date."""
    import pandas as pd
    from openpyxl import load_workbook
    path = Path(path)
    wb = load_workbook(path, read_only=True, data_only=True)
    if SHEET not in wb.sheetnames:
        raise ValueError(f"sheet {SHEET!r} not found; sheets are {wb.sheetnames}")
    rows = [list(r) for r in wb[SHEET].iter_rows(min_row=1, max_row=60, values_only=True)]
    width = max(len(r) for r in rows)
    rows = [r + [None] * (width - len(r)) for r in rows]

    name = path.name.split("_")[0]                         # e.g. dec26
    ed = pd.Timestamp(2000 + int(name[3:]), MONTHS.index(name[:3]) + 1, 1)
    release, release_source = _find_release_date(rows), "file"
    if release is None:
        # No readable date in the file (all editions Jan 2019 to Sep 2022). Use the rule seen in the
        # 51 editions that do print it: forecast date = first Thursday of the month, published the
        # following Tuesday (matches every one of them; see _first_thursday).
        release, release_source = _first_thursday(ed), "first_thursday_rule"

    month_i = next((i for i, r in enumerate(rows[:12]) if sum(_is_month_cell(c) for c in r[2:]) >= 6), None)
    if month_i is None:
        raise ValueError("could not find the month header row")
    brent_i = next((i for i, r in enumerate(rows) if str(r[0]).strip() == BRENT_ID), None)
    if brent_i is None:
        raise ValueError(f"series {BRENT_ID} not found in column A")

    year, recs = None, []
    for c in range(2, width):
        y = rows[month_i - 1][c] if month_i > 0 else None
        if y not in (None, ""):
            try:
                year = int(float(y))
            except (TypeError, ValueError):
                pass
        m = rows[month_i][c]
        if hasattr(m, "year") and hasattr(m, "month"):
            d = pd.Timestamp(m.year, m.month, 1)
        elif isinstance(m, str) and m.strip()[:3].lower() in MONTHS and year is not None:
            d = pd.Timestamp(year, MONTHS.index(m.strip()[:3].lower()) + 1, 1)
        else:
            continue
        v = pd.to_numeric(rows[brent_i][c], errors="coerce")
        if pd.notna(v):
            recs.append((d, float(v)))
    df = pd.DataFrame(recs, columns=["month_start", "brent"])
    if df.empty:
        raise ValueError("no Brent values parsed")
    steps = df["month_start"].dt.to_period("M").astype(int).diff().dropna()
    if not (steps == 1).all():
        raise ValueError("month columns are not consecutive; header parsing is off")

    name = path.name.split("_")[0]                         # e.g. dec26
    ed = pd.Timestamp(2000 + int(name[3:]), MONTHS.index(name[:3]) + 1, 1)
    df.insert(0, "edition", name)
    df.insert(1, "release_date", release)
    df["is_forecast"] = df["month_start"] >= ed            # assumption: edition month is first forecast month
    df["horizon_months"] = (df["month_start"].dt.year - ed.year) * 12 + (df["month_start"].dt.month - ed.month)
    df["available_date"] = _publication_date(release)
    df["release_source"] = release_source
    return df


def load_all():
    """All downloaded editions stacked, or None. Editions that fail to parse are reported, not hidden."""
    import pandas as pd
    files = sorted(STEO_DIR.glob("*_base.xlsx")) if STEO_DIR.exists() else []
    parts, failed = [], []
    for f in files:
        try:
            parts.append(parse_brent_edition(f))
        except Exception as exc:
            failed.append((f.name, str(exc)))
    for name, msg in failed:
        print(f"  (STEO {name} skipped: {msg})")
    if not parts:
        return None
    out = pd.concat(parts, ignore_index=True)
    fb = out.loc[out["release_source"] != "file", "edition"].nunique()
    if fb:
        print(f"  (STEO: {fb} editions had no readable release date; first-Thursday rule used)")
    return out


def compare_history(steo_df, monthly_df, tol: float = 0.5):
    """Sanity check: in the latest edition, HISTORICAL months should match the monthly mean of EIA's
    daily Brent. Returns (comparison frame, summary dict)."""
    import pandas as pd
    latest = steo_df[steo_df["release_date"] == steo_df["release_date"].max()]
    hist = latest[~latest["is_forecast"]][["month_start", "brent"]]
    m = monthly_df.rename(columns={"mean_price": "eia_daily_mean"})[["month_start", "eia_daily_mean"]].copy()
    m["month_start"] = pd.to_datetime(m["month_start"])
    both = hist.merge(m, on="month_start")
    both["diff"] = both["brent"] - both["eia_daily_mean"]
    return both, {"months_compared": len(both),
                  "max_abs_diff": float(both["diff"].abs().max()) if len(both) else float("nan"),
                  "months_over_tol": int((both["diff"].abs() > tol).sum())}
