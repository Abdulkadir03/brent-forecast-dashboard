"""Baker Hughes North America rig count (weekly), from manually registered Excel files.

Layout (seen 2026-12-11): sheet "NAM Weekly", long format, header row starts with "Country":
Country, County, Basin, GOM, DrillFor, Location, State/Province, Trajectory, Year, Month,
US_PublishDate, Rig Count Value. One row per location/type/week, so a weekly US total is a SUM.

Rules:
- US rows only (Country starts with "UNITED ST"); Canada is dropped.
- date = publish date (the Friday the count is released, Thursday in some holiday weeks).
- The Excel cell may display dd/mm/yyyy depending on regional settings. If dates arrive as text we
  try both day-first and month-first and keep whichever lands on Thursday/Friday.
- When files overlap, the NEWEST registered file wins; differences are reported, not hidden.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import pandas as pd

from brentcast.ingestion.files import MANUAL

SHEET = "NAM Weekly"
# newest first: later files win where weeks overlap
FILE_KEYS = ["rig_count_current", "rig_count_2013_2025"]
LEGACY_KEY = "rig_count_2000_2024"            # .xlsb, wide by state; only the TOTAL US column is used
LEGACY_SHEET = "US L & OS Split by State"
COLUMN = {"rig_us_total": "us_total", "rig_us_oil": "us_oil", "rig_us_gas": "us_gas"}


def _thu_fri_share(d: pd.Series) -> float:
    d = d.dropna()
    return float(d.dt.day_of_week.isin([3, 4]).mean()) if len(d) else 0.0


def to_dates(s: pd.Series) -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(s):
        return s
    num = pd.to_numeric(s, errors="coerce")                    # Excel serial numbers, also when the
    if num.notna().sum() >= 0.8 * max(int(s.notna().sum()), 1):  # column is object dtype (mixed header rows)
        return pd.to_datetime(num, unit="D", origin="1899-12-30", errors="coerce")
    first = pd.to_datetime(s, errors="coerce", dayfirst=False)
    second = pd.to_datetime(s, errors="coerce", dayfirst=True)
    best = first if _thu_fri_share(first) >= _thu_fri_share(second) else second
    return best


def _find_col(columns, prefix: str):
    for c in columns:
        if str(c).strip().lower().startswith(prefix):
            return c
    raise ValueError(f"No column starting with '{prefix}' in {list(columns)}")


def parse_weekly_long(path: str | Path) -> pd.DataFrame:
    """Weekly US totals from one 'NAM Weekly' file: columns date, us_total, us_oil, us_gas."""
    xl = pd.ExcelFile(path, engine="openpyxl")
    if SHEET not in xl.sheet_names:
        raise ValueError(f"{Path(path).name}: sheet '{SHEET}' not found; sheets are {xl.sheet_names}")
    raw = pd.read_excel(xl, sheet_name=SHEET, header=None)
    header_row = next((i for i in range(min(40, len(raw)))
                       if raw.iloc[i].fillna("").astype(str).str.strip().str.lower().eq("country").any()), None)
    if header_row is None:
        raise ValueError(f"{Path(path).name}: could not find the header row (a cell reading 'Country')")
    df = raw.iloc[header_row + 1:].copy()
    df.columns = raw.iloc[header_row].tolist()
    country = _find_col(df.columns, "country")
    drill = _find_col(df.columns, "drillfor")
    pub = _find_col(df.columns, "us_publish")
    val = _find_col(df.columns, "rig count")

    df = df[df[country].fillna("").astype(str).str.upper().str.strip().str.startswith("UNITED ST")].copy()
    if df.empty:
        raise ValueError(f"{Path(path).name}: no UNITED STATES rows found")
    df["date"] = to_dates(df[pub]).dt.normalize()
    df["rigs"] = pd.to_numeric(df[val], errors="coerce")
    df = df.dropna(subset=["date", "rigs"])
    share = _thu_fri_share(df["date"].drop_duplicates())
    if share < 0.8:
        raise ValueError(f"{Path(path).name}: only {share:.0%} of publish dates fall on Thu/Fri; "
                         "date format looks wrong")
    kind = df[drill].fillna("").astype(str).str.upper().str.strip()
    out = pd.DataFrame({
        "us_total": df.groupby("date")["rigs"].sum(),
        "us_oil": df[kind == "OIL"].groupby("date")["rigs"].sum(),
        "us_gas": df[kind == "GAS"].groupby("date")["rigs"].sum(),
    }).fillna(0.0).astype(float)
    return out.reset_index().sort_values("date").reset_index(drop=True)


def parse_legacy_frame(raw: pd.DataFrame) -> pd.DataFrame:
    """Weekly US total from the wide legacy sheet (already read with header=None).

    Layout (seen 2026-12-11): a header row whose first cell is DATE; the row above it holds group
    names, one of which is 'TOTAL US' (merged over Land / Offshore / TOTAL). We take the TOTAL column
    at or right of that group. Dates may be Excel serial numbers (xlsb) or datetimes.
    """
    header_row = next((i for i in range(min(30, len(raw)))
                       if str(raw.iloc[i, 0]).strip().upper() == "DATE"), None)
    if header_row is None or header_row == 0:
        raise ValueError("legacy sheet: could not find the DATE header row")
    group = raw.iloc[header_row - 1].fillna("").astype(str).str.strip().str.upper()
    hits = [j for j, v in enumerate(group) if str(v).startswith("TOTAL US")]
    if not hits:
        raise ValueError("legacy sheet: no 'TOTAL US' group header found")
    head = raw.iloc[header_row].fillna("").astype(str).str.strip().str.upper()
    col = next((j for j in range(hits[0], len(head)) if head.iloc[j] == "TOTAL"), None)
    if col is None:
        raise ValueError("legacy sheet: no TOTAL column under 'TOTAL US'")
    body = raw.iloc[header_row + 1:]
    out = pd.DataFrame({"date": to_dates(body.iloc[:, 0]).dt.normalize(),
                        "us_total": pd.to_numeric(body.iloc[:, col], errors="coerce")}).dropna()
    share = _thu_fri_share(out["date"])
    if share < 0.8:
        raise ValueError(f"legacy sheet: only {share:.0%} of dates fall on Thu/Fri")
    out["us_oil"] = float("nan")
    out["us_gas"] = float("nan")
    return out.sort_values("date").reset_index(drop=True)


def parse_legacy_xlsb(path: str | Path) -> pd.DataFrame:
    raw = pd.read_excel(path, sheet_name=LEGACY_SHEET, header=None, engine="pyxlsb")
    return parse_legacy_frame(raw)


def merge_newest(frames_newest_first: list[pd.DataFrame]) -> tuple[pd.DataFrame, dict]:
    """Combine overlapping files; the first (newest) frame wins. Returns (merged, report)."""
    merged = frames_newest_first[0].set_index("date")
    report = {"overlap_weeks": 0, "differing_weeks": 0}
    for older in frames_newest_first[1:]:
        older = older.set_index("date")
        common = merged.index.intersection(older.index)
        report["overlap_weeks"] += len(common)
        if len(common):
            report["differing_weeks"] += int((merged.loc[common, "us_total"]
                                              != older.loc[common, "us_total"]).sum())
        merged = pd.concat([merged, older.loc[older.index.difference(merged.index)]])
    return merged.sort_index().reset_index(), report


def _latest_file(key: str) -> Path | None:
    files = sorted(f for f in MANUAL.glob(f"{key}_*") if f.suffix.lower() in (".xlsx", ".xlsm"))
    return files[-1] if files else None


def _legacy_file() -> Path | None:
    files = sorted(MANUAL.glob(f"{LEGACY_KEY}_*.xlsb"))
    return files[-1] if files else None


@lru_cache(maxsize=4)
def _weekly(paths: tuple[str, ...], legacy: str = "") -> tuple[pd.DataFrame, dict]:
    frames = [parse_weekly_long(p) for p in paths]
    if legacy:
        frames.append(parse_legacy_xlsb(legacy))      # oldest, so it only fills weeks the others lack
    return merge_newest(frames)


def load_series(key: str) -> pd.DataFrame | None:
    """date, value for a registry key (rig_us_total, rig_us_oil, rig_us_gas), or None if no files."""
    paths = tuple(str(p) for p in (_latest_file(k) for k in FILE_KEYS) if p is not None)
    legacy = _legacy_file()
    if not paths and legacy is None:
        return None
    merged, report = _weekly(paths, str(legacy) if legacy else "")
    if report["differing_weeks"]:
        print(f"  (rig count: {report['differing_weeks']} of {report['overlap_weeks']} overlapping "
              "weeks differ between files; newest file used)")
    out = merged[["date", COLUMN[key]]].rename(columns={COLUMN[key]: "value"})
    return out.dropna(subset=["value"]).reset_index(drop=True)
