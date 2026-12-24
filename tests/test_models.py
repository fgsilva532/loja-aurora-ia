import numpy as np
import pandas as pd

from store_ai import churn_risk, sample_data, sales_forecast
from store_ai.export_powerbi import export
from store_ai.database import connect
from store_ai.monitoring import psi


def prepare(tables):
    c, p = (t.copy() for t in tables)
    c["cadastro"] = pd.to_datetime(c["cadastro"])
    for col in ("data", "entrega_prevista"):
        p[col] = pd.to_datetime(p[col])
    return c, p


def test_data_is_reproducible_and_fictitious(tables):
    other = sample_data.generate(n_customers=600)
    pd.testing.assert_frame_equal(tables[1], other[1])
    for doc in tables[0].query("pais == 'BR'")["documento"].head(50):
        n = [int(x) for x in doc if x.isdigit()]
        assert sample_data._check_digit(sum(a * b for a, b in zip(n[:10], range(11, 1, -1)))) != n[10]


def test_features_do_not_use_the_future(tables):
    c, p = prepare(tables)
    cutoff = pd.Timestamp("2026-03-01")
    full = churn_risk.features(c, p, cutoff)
    past_only = churn_risk.features(c, p[p["data"] < cutoff], cutoff)
    pd.testing.assert_frame_equal(full, past_only)
    # Changing a delay still unknown at the cutoff cannot change the features.
    q = p.copy()
    q.loc[q["entrega_prevista"] >= cutoff, ["atraso_dias", "reclamou"]] = [9, 1]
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
    banco = tmp_path / "x.db"
    with connect(banco) as con:
        tables[0].to_sql("clientes", con, index=False)
        tables[1].to_sql("pedidos", con, index=False)
        pd.DataFrame({"data_prevista": ["2026-12-01"] * 2, "categoria": ["Total", "Roupas"]}).to_sql("previsoes_vendas", con)
        pd.DataFrame({"cliente_id": [1]}).to_sql("risco_clientes", con)
    export(banco, tmp_path / "csv")
    texto = "".join(f.read_text("utf-8") for f in (tmp_path / "csv").glob("*.csv"))
    assert not any(v in texto for v in (*tables[0]["documento"], *tables[0]["email"], *tables[0]["telefone"]))


def test_same_silence_weighs_more_for_frequent_buyers():
    cutoff = pd.Timestamp("2026-06-01")
    dates = {1: pd.date_range(end="2026-05-01", periods=20, freq="10D"), 2: pd.to_datetime(["2025-10-01", "2026-05-01"])}
    pedidos = pd.concat([pd.DataFrame({"cliente_id": c, "data": d}) for c, d in dates.items()], ignore_index=True)
    pedidos = pedidos.assign(entrega_prevista=pedidos["data"] + pd.Timedelta(days=7), atraso_dias=0, reclamou=0)
    x = churn_risk.features(pd.DataFrame({"cliente_id": [1, 2]}), pedidos, cutoff)
    assert x.loc[1, "recencia"] == x.loc[2, "recencia"]
    assert x.loc[1, "atraso_relativo"] > 3 * x.loc[2, "atraso_relativo"]
