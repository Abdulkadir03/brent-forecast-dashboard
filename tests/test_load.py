import duckdb
import pandas as pd
import pytest

from brentcast.features.asof import asof_history, asof_snapshot
from brentcast.load import BuildError, available_dates, build_from_frames
from brentcast.ingestion.registry import BY_KEY

TODAY = pd.Timestamp("2026-12-09")


def daily(start, values):
    return pd.DataFrame({"date": pd.bdate_range(start, periods=len(values)), "value": values})


def frames():
    n = 30
    return {
        "brent_eia": daily("2024-01-01", [80 + i * 0.1 for i in range(n)]),
        "wti_eia": daily("2024-01-01", [75 + i * 0.1 for i in range(n)]),
        "crude_stocks": pd.DataFrame({"date": pd.to_datetime(["2024-01-05", "2024-01-12", "2024-01-19"]),
                                      "value": [400.0, 401.0, 402.0]}),
        "indpro": pd.DataFrame({"date": pd.to_datetime(["2023-11-01", "2023-12-01"]),
                                "value": [100.0, 101.0]}),
    }


def con_built(fr=None):
    con = duckdb.connect(":memory:")
    build_from_frames(con, fr or frames(), today=TODAY)
    return con


def test_available_date_rules():
    w = available_dates(pd.Series(pd.to_datetime(["2024-01-05"])), BY_KEY["crude_stocks"])
    assert w.iloc[0] == pd.Timestamp("2024-01-11")           # Friday + 6
    m = available_dates(pd.Series(pd.to_datetime(["2023-12-01"])), BY_KEY["indpro"])
    assert m.iloc[0] == pd.Timestamp("2024-01-17")           # Dec month end + 17


def test_no_leakage_in_snapshot():
    con = con_built()
    for as_of in ["2024-01-08", "2024-01-10", "2024-01-12", "2024-01-31"]:
        snap = asof_snapshot(con, as_of)
        assert (pd.to_datetime(snap["available_date"]) <= pd.Timestamp(as_of)).all()
    # weekly stocks for week ending Jan 12 are not public on Jan 12 itself
    snap = asof_snapshot(con, "2024-01-12").set_index("key")
    assert pd.Timestamp(snap.loc["crude_stocks", "period_date"]) == pd.Timestamp("2024-01-05")


def test_asof_history_never_contains_future_rows():
    con = con_built()
    h = asof_history(con, "brent_eia", "2024-01-10")
    assert (pd.to_datetime(h["available_date"]) <= pd.Timestamp("2024-01-10")).all()


def test_weekly_uses_observed_days_only_no_ffill():
    fr = frames()
    fr["brent_eia"] = fr["brent_eia"][fr["brent_eia"]["date"] != pd.Timestamp("2024-01-03")]  # holiday
    con = con_built(fr)
    row = con.execute("SELECT n_obs FROM clean.brent_weekly WHERE week_ending = DATE '2024-01-05'").fetchone()
    assert row[0] == 4
    total = con.execute("SELECT count(*) FROM clean.brent_daily").fetchone()[0]
    assert total == len(fr["brent_eia"])                      # nothing was filled in


def test_nan_values_are_dropped_not_filled():
    fr = frames()
    fr["brent_eia"].loc[5, "value"] = float("nan")
    con = con_built(fr)
    assert con.execute("SELECT count(*) FROM clean.brent_daily").fetchone()[0] == 29


def test_build_fails_on_duplicate_dates():
    fr = frames()
    fr["brent_eia"] = pd.concat([fr["brent_eia"], fr["brent_eia"].iloc[[0]]])
    with pytest.raises(BuildError):
        build_from_frames(duckdb.connect(":memory:"), fr, today=TODAY)


def test_build_fails_on_negative_brent():
    fr = frames()
    fr["brent_eia"].loc[3, "value"] = -5.0
    with pytest.raises(BuildError):
        build_from_frames(duckdb.connect(":memory:"), fr, today=TODAY)


def test_negative_wti_allowed_and_flagged():
    fr = frames()
    fr["wti_eia"].loc[3, "value"] = -37.0
    con = con_built(fr)
    assert con.execute("SELECT count(*) FROM clean.wti_daily WHERE non_positive_price").fetchone()[0] == 1


def test_connection_usable_after_build_for_more_work():
    # regression: counts used fetchone(), which left the result open and broke the next register()
    con = con_built()
    con.register("tmp_after", pd.DataFrame({"a": [1]}))
    assert con.execute("SELECT count(*) FROM tmp_after").fetchall()[0][0] == 1


def test_private_series_excluded_from_public_view():
    from brentcast.ingestion.registry import BY_KEY, SERIES, private_keys, public_keys
    assert not BY_KEY["rig_us_total"].public and not BY_KEY["rig_us_oil"].public
    assert set(private_keys()) == {"rig_us_total", "rig_us_oil"}
    assert all(s.public for s in SERIES if s.source != "manual")
    fr = frames()
    fr["rig_us_total"] = pd.DataFrame({"date": pd.to_datetime(["2024-01-05", "2024-01-12"]),
                                       "value": [620.0, 618.0]})
    con = con_built(fr)
    clean_keys = {r[0] for r in con.execute("SELECT DISTINCT key FROM clean.series_long").fetchall()}
    public = {r[0] for r in con.execute("SELECT DISTINCT key FROM public.series_long").fetchall()}
    assert "rig_us_total" in clean_keys and "rig_us_total" not in public
    assert public == clean_keys - {"rig_us_total"}
    assert set(public_keys()) >= public
