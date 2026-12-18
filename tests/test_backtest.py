import numpy as np
import pandas as pd
import pytest

from brentcast.backtest import data as D
from brentcast.backtest.engine import forecast_at_origin, run_weekly
from brentcast.backtest.metrics import add_regimes, dm_test, score
from brentcast.models import baselines
from brentcast.models.ets_arima import Arima, ets


def synth(start="2000-01-03", end="2016-12-30", seed=0):
    dates = pd.bdate_range(start, end)
    price = 50 * np.exp(np.cumsum(np.random.default_rng(seed).normal(0, 0.02, len(dates))))
    return pd.DataFrame({"date": dates, "brent": price, "available_date": dates + pd.Timedelta(days=1)})


MODELS = {"naive": baselines.naive, "drift": baselines.drift, "ets": ets, "arima": Arima()}


def test_no_leakage_future_rows_cannot_change_a_forecast():
    daily = synth()
    w = pd.Timestamp("2010-06-04")                               # a Friday
    base, _, _ = forecast_at_origin(daily, w, MODELS, 13)
    bad = daily.copy()
    bad.loc[bad["available_date"] > D.origin_date(w), "brent"] = 1e6   # poison everything not yet public
    after, _, _ = forecast_at_origin(bad, w, MODELS, 13)
    for name in MODELS:
        assert np.allclose(base[name], after[name], equal_nan=True), name


def test_leakage_test_has_teeth():
    """If the as-of filter were switched off the same poisoning DOES change forecasts."""
    daily = synth()
    w = pd.Timestamp("2010-06-04")
    base, _, _ = forecast_at_origin(daily, w, {"naive": baselines.naive, "drift": baselines.drift}, 4)
    bad = daily.copy()
    bad.loc[bad["available_date"] > D.origin_date(w), "brent"] = 1e6
    bad["available_date"] = pd.Timestamp("1990-01-01")           # filter disabled
    after = forecast_at_origin(bad, w, {"naive": baselines.naive, "drift": baselines.drift}, 4)
    assert after is None or not np.allclose(base["drift"], after[0]["drift"])


def test_friday_price_is_in_the_saturday_origin_but_not_earlier():
    daily = synth()
    w = pd.Timestamp("2010-06-04")
    assert D.asof_weekly_closes(daily, D.origin_date(w)).index[-1] == w
    assert D.asof_weekly_closes(daily, w)["last_date"].iloc[-1] < w     # on Friday itself it is not yet public


def test_targets_line_up_and_unfinished_periods_are_dropped():
    dates = pd.bdate_range("2020-01-01", "2020-03-18")           # ends on a Wednesday, mid-March
    daily = pd.DataFrame({"date": dates, "brent": np.arange(len(dates), dtype=float) + 50,
                          "available_date": dates + pd.Timedelta(days=1)})
    rw = D.realised_weekly(daily)
    assert rw.index.max() == pd.Timestamp("2020-03-13")          # week of 16-20 March is unfinished
    rm = D.realised_monthly(daily)
    assert rm.index.max() == pd.Timestamp("2020-02-01")          # March unfinished
    out = run_weekly(daily, {"naive": baselines.naive}, horizons=(1, 2), first_origin="2020-01-17", progress=False)
    r = out[(out["origin_week"] == "2020-01-24") & (out["horizon"] == 2)].iloc[0]
    assert r["target_week"] == pd.Timestamp("2020-02-07")
    assert r["realised"] == rw.loc["2020-02-07", "close"]
    assert r["forecast"] == pytest.approx(rw.loc["2020-01-24", "close"])


def test_holiday_week_keeps_last_observed_price_and_n_obs():
    daily = synth("2020-01-01", "2020-02-28")
    daily = daily[daily["date"] != pd.Timestamp("2020-02-14")].reset_index(drop=True)   # Friday missing
    wk = D.weekly_closes(daily)
    assert wk.loc["2020-02-14", "n_obs"] == 4
    assert wk.loc["2020-02-14", "last_date"] == pd.Timestamp("2020-02-13")


def test_score_naive_is_one_and_dm_prefers_the_better_model():
    rng = np.random.default_rng(1)
    n = 200
    realised = 80 + rng.normal(0, 3, n)
    last = np.full(n, 80.0)
    ow = pd.date_range("2015-01-02", periods=n, freq="7D")
    base = dict(origin_week=ow, origin=ow + pd.Timedelta(days=1), horizon=1, target_week=ow + pd.Timedelta(weeks=1),
                last_price=last, realised=realised, train_n=1, n_obs_target=5)
    fc = pd.concat([pd.DataFrame({**base, "model": "naive", "forecast": last}),
                    pd.DataFrame({**base, "model": "good", "forecast": realised + rng.normal(0, 1, n)})])
    s = score(fc).set_index("model")
    assert s.loc["naive", "rel_mae"] == pytest.approx(1.0)
    assert s.loc["good", "rel_mae"] < 0.5
    e_good, e_naive = np.random.default_rng(2).normal(0, 1, 300), np.random.default_rng(3).normal(0, 3, 300)
    assert dm_test(e_good, e_naive, 1)["mean_diff"] > 0 and dm_test(e_good, e_naive, 1)["p_value"] < 0.01
    assert np.isnan(dm_test(e_naive, e_naive, 4)["dm_stat"])     # identical errors: no variance


def test_regimes_use_only_information_at_the_origin():
    daily = synth("2000-01-03", "2014-12-31")
    out = run_weekly(daily, {"naive": baselines.naive}, horizons=(1,), first_origin="2005-01-07", progress=False)
    lab = add_regimes(out, daily)
    assert set(lab["regime"].dropna()) <= {"calm", "volatile"}
    # poisoning data published after the origin must not change that origin's label
    o = out["origin"].iloc[100]
    bad = daily.copy()
    bad.loc[bad["available_date"] > o, "brent"] *= 3
    lab2 = add_regimes(out, bad)
    assert lab.loc[lab["origin"] == o, "regime"].tolist() == lab2.loc[lab2["origin"] == o, "regime"].tolist()
