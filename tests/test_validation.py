import pandas as pd

from brentcast import validation as v
from brentcast.ingestion.common import SchemaError, check_shape
import pytest


def make(dates, values):
    return pd.DataFrame({"date": pd.to_datetime(dates), "value": values})


def test_duplicates_detected():
    df = make(["2024-01-01", "2024-01-01", "2024-01-02"], [1.0, 1.0, 2.0])
    assert v.check_duplicates(df)


def test_future_dates_detected():
    df = make(["2024-01-01", "2030-01-01"], [1.0, 2.0])
    assert v.check_future_dates(df, today=pd.Timestamp("2025-01-01"))


def test_brent_negative_is_flagged_but_wti_is_allowed():
    df = make(["2020-04-20"], [-37.0])
    assert v.check_range(df, "RBRTE")
    assert not v.check_range(df, "RWTC")


def test_continuity_gap():
    df = make(["2024-01-01", "2024-01-20"], [1.0, 2.0])
    assert v.check_continuity(df, max_gap_days=5)


def test_shape_check_fails_loudly():
    with pytest.raises(SchemaError):
        check_shape(pd.DataFrame({"a": [1]}), "X")
