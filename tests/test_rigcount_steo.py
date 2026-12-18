from datetime import datetime

import pandas as pd
import pytest
from openpyxl import Workbook

from brentcast.ingestion import rigcount, steo

HEADER = ["Country", "County", "Basin", "GOM", "DrillFor", "Location", "State/Province",
          "Trajectory", "Year", "Month", "US_PublishDate", "Rig Count Value"]


def make_xlsx(path, rows, sheet="NAM Weekly"):
    wb = Workbook()
    ws = wb.active
    ws.title = sheet
    ws["A1"] = "NORTH AMERICA Weekly Rig Count Report"
    ws.append([])
    for _ in range(8):
        ws.append([])
    ws.append(HEADER)                       # header lands on row 11, as in the real files
    for r in rows:
        ws.append(r)
    wb.save(path)


def row(country, drill, d, n):
    return [country, "X", "Other", "No", drill, "Land", "S", "Horizontal", d.year, d.month, d, n]


FRI1, FRI2 = datetime(2024, 1, 5), datetime(2024, 1, 12)


def rows():
    return [row("UNITED STATES", "Oil", FRI1, 100), row("UNITED STATES", "Gas", FRI1, 50),
            row("UNITED STATES", "Miscellaneous", FRI1, 2), row("CANADA", "Oil", FRI1, 999),
            row("UNITED STATES", "Oil", FRI2, 110), row("UNITED STATES", "Gas", FRI2, 45)]


def test_parse_sums_us_only(tmp_path):
    f = tmp_path / "a.xlsx"
    make_xlsx(f, rows())
    df = rigcount.parse_weekly_long(f).set_index("date")
    assert df.loc["2024-01-05", "us_total"] == 152          # Canada excluded
    assert df.loc["2024-01-05", "us_oil"] == 100
    assert df.loc["2024-01-12", "us_gas"] == 45


def test_text_dates_dayfirst_detected(tmp_path):
    f = tmp_path / "b.xlsx"
    r = rows()
    for x in r:                                             # "05/01/2024" is 5 January (a Friday)
        x[10] = x[10].strftime("%d/%m/%Y")
    make_xlsx(f, r)
    df = rigcount.parse_weekly_long(f)
    assert list(df["date"]) == [pd.Timestamp("2024-01-05"), pd.Timestamp("2024-01-12")]


def test_bad_dates_rejected(tmp_path):
    f = tmp_path / "c.xlsx"
    r = [row("UNITED STATES", "Oil", datetime(2024, 1, 3 + i), 10) for i in range(7)]  # all weekdays
    r = [x for x in r if x[10].weekday() not in (3, 4)]
    make_xlsx(f, r)
    with pytest.raises(ValueError):
        rigcount.parse_weekly_long(f)


def test_wrong_sheet_message(tmp_path):
    f = tmp_path / "d.xlsx"
    make_xlsx(f, rows(), sheet="Other")
    with pytest.raises(ValueError, match="NAM Weekly"):
        rigcount.parse_weekly_long(f)


def test_merge_prefers_newest_and_reports_differences():
    new = pd.DataFrame({"date": pd.to_datetime(["2024-01-12", "2024-01-19"]),
                        "us_total": [200.0, 210.0], "us_oil": 1.0, "us_gas": 1.0})
    old = pd.DataFrame({"date": pd.to_datetime(["2024-01-05", "2024-01-12"]),
                        "us_total": [190.0, 199.0], "us_oil": 1.0, "us_gas": 1.0})
    merged, rep = rigcount.merge_newest([new, old])
    assert len(merged) == 3
    assert merged.set_index("date").loc["2024-01-12", "us_total"] == 200.0
    assert rep == {"overlap_weeks": 1, "differing_weeks": 1}


def test_steo_edition_names_and_urls():
    assert steo.edition_names((2025, 11), (2026, 2)) == ["nov25", "dec25", "jan26", "feb26"]
    assert steo.url_for("oct26").endswith("/archives/oct26_base.xlsx")
    assert steo.url_for("jun13").endswith("jun13_base.xlsx")
    assert steo.url_for("dec12").endswith("dec12_base.xls")


class FakeSession:
    def __init__(self):
        self.headers, self.calls = {}, []

    def get(self, url, timeout=0):
        self.calls.append(url)
        class R: pass
        r = R()
        r.status_code, r.content = (404, b"") if "nov26" in url else (200, b"xlsx-bytes")
        return r


def test_steo_fetch_idempotent_and_handles_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(steo, "STEO_DIR", tmp_path)
    s = FakeSession()
    first = steo.fetch((2026, 10), (2026, 11), pause=0, session=s)
    assert first == [("oct26", "NEW"), ("nov26", "MISSING")]
    second = steo.fetch((2026, 10), (2026, 11), pause=0, session=s)
    assert second[0] == ("oct26", "SAME")


def test_steo_inspect_finds_brent(tmp_path):
    wb = Workbook()
    wb.active.title = "Dates"
    ws = wb.create_sheet("2tab")
    ws["A8"], ws["B8"] = "BREPUUS", "Crude Oil Brent Spot (dollars per barrel)"
    f = tmp_path / "x.xlsx"
    wb.save(f)
    out = steo.inspect(f)
    assert "BRENT" in out and "BREPUUS" in out and "2tab" in out


# ---------------- legacy xlsb frame + STEO Brent parsing ----------------
def serial(d):
    return float((pd.Timestamp(d) - pd.Timestamp("1899-12-30")).days)


def test_legacy_total_column_found():
    n = 3
    raw = pd.DataFrame([[None] * 6 for _ in range(10)])
    raw.iloc[5, 1] = "Texas"
    raw.iloc[5, 3] = "TOTAL US"
    raw.iloc[6] = ["DATE", "Land", "Offshore", "Land", "Offshore", "TOTAL"]
    for i, d in enumerate(["2000-01-07", "2000-01-14", "2000-01-21"]):
        raw.iloc[7 + i] = [serial(d), 271, 20, 659 + i, 127, 786 + i]
    out = rigcount.parse_legacy_frame(raw)
    assert list(out["us_total"]) == [786.0, 787.0, 788.0]
    assert out["date"].iloc[0] == pd.Timestamp("2000-01-07")


def test_legacy_missing_total_us_header():
    raw = pd.DataFrame([["DATE", 1], [serial("2000-01-07"), 5]])
    with pytest.raises(ValueError):
        rigcount.parse_legacy_frame(raw)


def make_steo(path, text_months=True):
    wb = Workbook()
    wb.active.title = "Dates"
    ws = wb.create_sheet("2tab")
    ws["A3"], ws["A4"] = "Forecast date:", "Thursday, December 3, 2026"
    months = [(2026, m) for m in range(9, 13)] + [(2027, m) for m in range(1, 4)]
    names = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    prev_year = None
    for k, (y, m) in enumerate(months):
        col = 3 + k
        if text_months:
            if y != prev_year:
                ws.cell(row=3, column=col, value=y)       # year only on the first column of its block
                prev_year = y
            ws.cell(row=4, column=col, value=names[m - 1])
        else:
            ws.cell(row=4, column=col, value=datetime(y, m, 1))
        ws.cell(row=7, column=col, value=60.0 + k)
    ws["A6"], ws["A7"], ws["B7"] = "WTIPUUS", "BREPUUS", "Brent Spot Average"
    wb.save(path)


@pytest.mark.parametrize("text_months", [True, False])
def test_steo_brent_parse(tmp_path, text_months):
    f = tmp_path / "dec26_base.xlsx"
    make_steo(f, text_months)
    df = steo.parse_brent_edition(f)
    assert df["month_start"].iloc[0] == pd.Timestamp("2026-09-01")
    assert df["month_start"].iloc[-1] == pd.Timestamp("2027-03-01")
    assert list(df["brent"])[:2] == [60.0, 61.0]
    assert df["release_date"].iloc[0] == pd.Timestamp("2026-12-03")
    fc = df.set_index("month_start")["is_forecast"]
    assert not fc[pd.Timestamp("2026-11-01")] and fc[pd.Timestamp("2026-12-01")]
    assert df.set_index("month_start").loc["2027-02-01", "horizon_months"] == 2


def test_steo_missing_brent_row_message(tmp_path):
    f = tmp_path / "dec26_base.xlsx"
    make_steo(f)
    from openpyxl import load_workbook
    wb = load_workbook(f)
    wb["2tab"]["A7"] = "OTHER"
    wb.save(f)
    with pytest.raises(ValueError, match="BREPUUS"):
        steo.parse_brent_edition(f)


def test_steo_history_comparison():
    s = pd.DataFrame({"release_date": pd.to_datetime(["2026-12-03"] * 3),
                      "month_start": pd.to_datetime(["2026-10-01", "2026-11-01", "2026-12-01"]),
                      "brent": [100.0, 95.0, 90.0], "is_forecast": [False, False, True]})
    m = pd.DataFrame({"month_start": pd.to_datetime(["2026-10-01", "2026-11-01"]),
                      "mean_price": [100.1, 94.0]})
    both, summ = steo.compare_history(s, m)
    assert summ["months_compared"] == 2 and summ["months_over_tol"] == 1


# ---------------- release-date detection (seen in real EIA files) ----------------
def test_release_date_standard_and_typo_and_label_in_other_column():
    rows = [("x", None), ("Forecast date:", None), ("Thursday, December 3, 2026", None)]
    assert steo._find_release_date(rows) == pd.Timestamp("2026-12-03")
    typo = [(None, None), ("Tuesday Augutst 3, 2023", None)]               # EIA typo in the aug23 file
    assert steo._find_release_date(typo) == pd.Timestamp("2023-08-03")
    other_col = [(None, "Release date:", "December 6, 2021")]
    assert steo._find_release_date(other_col) == pd.Timestamp("2021-12-06")
    title = [(None, "U.S. Energy Information Administration | Short-Term Energy Outlook - December 2026")]
    assert steo._find_release_date(title) is None                           # month + year only: not a date


def test_missing_release_date_uses_first_thursday_rule(tmp_path):
    f = tmp_path / "jan19_base.xlsx"
    make_steo(f)                                                            # dec26 layout, then remove the date
    from openpyxl import load_workbook
    wb = load_workbook(f)
    ws = wb["2tab"]
    for row in ws.iter_rows(min_row=1, max_row=6, max_col=1):
        for c in row:
            if isinstance(c.value, str) and ("Forecast" in c.value or "2026" in c.value):
                c.value = None
    wb.save(f)
    df = steo.parse_brent_edition(f)
    assert (df["release_source"] == "first_thursday_rule").all()
    assert (df["release_date"] == pd.Timestamp("2019-01-03")).all()         # first Thursday of Jan 2019
    assert (df["available_date"] == pd.Timestamp("2019-01-08")).all()       # the Tuesday after


def test_first_thursday_rule_reproduces_known_publication_dates():
    known = {"2026-12-01": "2026-12-08", "2023-06-01": "2023-06-06", "2024-07-01": "2024-07-09",
             "2025-04-01": "2025-04-08", "2025-01-01": "2025-01-14", "2026-01-01": "2026-01-13", "2026-03-01": "2026-03-10", "2022-10-01": "2022-10-11"}
    for month, pub in known.items():
        assert steo._publication_date(steo._first_thursday(pd.Timestamp(month))) == pd.Timestamp(pub)


def test_publication_date_is_tuesday_after_forecast_date(tmp_path):
    assert steo._publication_date(pd.Timestamp("2026-12-03")) == pd.Timestamp("2026-12-08")  # Thu -> Tue
    assert steo._publication_date(pd.Timestamp("2026-12-08")) == pd.Timestamp("2026-12-15")  # never same day
    f = tmp_path / "dec26_base.xlsx"
    make_steo(f)
    df = steo.parse_brent_edition(f)
    assert (df["release_date"] == pd.Timestamp("2026-12-03")).all()
    assert (df["available_date"] == pd.Timestamp("2026-12-08")).all()
