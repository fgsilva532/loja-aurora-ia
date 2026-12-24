import numpy as np
import pandas as pd

from store_ai import churn_risk, sample_data, sales_forecast
from store_ai.export_powerbi import export
from store_ai.database import connect
from store_ai.monitoring import psi


def prepare(tables):
    c, p = (t.copy() for t in tables)
    c["registered_on"] = pd.to_datetime(c["registered_on"])
    for col in ("date", "expected_delivery"):
        p[col] = pd.to_datetime(p[col])
    return c, p


def test_data_is_reproducible_and_fictitious(tables):
    other = sample_data.generate(n_customers=600)
    pd.testing.assert_frame_equal(tables[1], other[1])
    for doc in tables[0].query("country == 'BR'")["document"].head(50):
        n = [int(x) for x in doc if x.isdigit()]
        assert sample_data._check_digit(sum(a * b for a, b in zip(n[:10], range(11, 1, -1)))) != n[10]


def test_features_do_not_use_the_future(tables):
    c, p = prepare(tables)
    cutoff = pd.Timestamp("2026-03-01")
    full = churn_risk.features(c, p, cutoff)
    past_only = churn_risk.features(c, p[p["date"] < cutoff], cutoff)
    pd.testing.assert_frame_equal(full, past_only)
    # Changing a delay still unknown at the cutoff cannot change the features.
    q = p.copy()
    q.loc[q["expected_delivery"] >= cutoff, ["delay_days", "complained"]] = [9, 1]
    pd.testing.assert_frame_equal(full, churn_risk.features(c, q, cutoff))


def test_forecast_and_baseline(tables):
    series = sales_forecast.daily_series(prepare(tables)[1])["Total"]
    p = sales_forecast.predict(series, 14, 0.05, "additive")
    assert p["ds"].min() == series["ds"].max() + pd.Timedelta(days=1)
    assert (p["yhat_lower"] <= p["yhat_upper"]).all() and (p["yhat"] >= 0).all()
    same_day = series[series["ds"].dt.day_of_week == p["ds"].iloc[0].day_of_week]["y"].tail(4)
    assert np.isclose(p["baseline"].iloc[0], same_day.mean())


def test_psi_detects_drift():
    rng = np.random.default_rng(0)
    a = pd.Series(rng.normal(size=5000))
    assert psi(a, pd.Series(rng.normal(size=5000))) < 0.05 < 0.2 < psi(a, pd.Series(rng.normal(1, 1, 5000)))


def test_export_without_personal_data(tables, tmp_path):
    db = tmp_path / "x.db"
    with connect(db) as con:
        tables[0].to_sql("customers", con, index=False)
        tables[1].to_sql("orders", con, index=False)
        pd.DataFrame({"target_date": ["2026-12-01"] * 2, "category": ["Total", "Clothing"]}).to_sql("sales_forecasts", con)
        pd.DataFrame({"customer_id": [1]}).to_sql("churn_risk", con)
    export(db, tmp_path / "csv")
    text = "".join(f.read_text("utf-8") for f in (tmp_path / "csv").glob("*.csv"))
    assert not any(v in text for v in (*tables[0]["document"], *tables[0]["email"], *tables[0]["phone"]))


def test_same_silence_weighs_more_for_frequent_buyers():
    cutoff = pd.Timestamp("2026-06-01")
    dates = {1: pd.date_range(end="2026-05-01", periods=20, freq="10D"), 2: pd.to_datetime(["2025-10-01", "2026-05-01"])}
    orders = pd.concat([pd.DataFrame({"customer_id": c, "date": d}) for c, d in dates.items()], ignore_index=True)
    orders = orders.assign(expected_delivery=orders["date"] + pd.Timedelta(days=7), delay_days=0, complained=0)
    x = churn_risk.features(pd.DataFrame({"customer_id": [1, 2]}), orders, cutoff)
    assert x.loc[1, "recency"] == x.loc[2, "recency"]
    assert x.loc[1, "relative_silence"] > 3 * x.loc[2, "relative_silence"]
