"""Daily revenue forecast with Prophet, compared with the average of the previous 4 weeks.

Run: python -m store_ai.sales_forecast
"""

import json
import logging
from itertools import product

import numpy as np
import pandas as pd
from prophet import Prophet

from .database import connect
from .config import ROOT

logging.getLogger("cmdstanpy").setLevel(logging.WARNING)
HORIZON, WEEK = 28, 7
TEST_CUTOFFS, TUNING_CUTOFFS = 4, 3
VERSION = "prophet-1"
GRID = list(product([0.01, 0.05, 0.2], ["additive", "multiplicative"]))


def daily_series(pedidos: pd.DataFrame) -> dict[str, pd.DataFrame]:
    dias = pd.date_range(pedidos["data"].min(), pedidos["data"].max(), name="ds")
    table = pedidos.pivot_table(index="data", columns="categoria", values="valor", aggfunc="sum")
    table = table.reindex(dias).fillna(0.0)
    table["Total"] = table.sum(axis=1)
    return {c: table[c].rename("y").reset_index() for c in table.columns}


def eventos(start: int, end: int) -> pd.DataFrame:
    """Commercial dates known in advance, which is why they can go into the model."""
    rows = []
    for year in range(start, end + 1):
        black_friday = pd.Timestamp(year, 11, 1) + pd.offsets.WeekOfMonth(week=3, weekday=4)
        rows.append({"holiday": "black_friday", "ds": black_friday, "lower_window": -1, "upper_window": 3})
        rows.append({"holiday": "natal", "ds": pd.Timestamp(year, 12, 23), "lower_window": -18, "upper_window": 0})
    return pd.DataFrame(rows)


def predict(training: pd.DataFrame, steps: int, flexibility: float, modo: str) -> pd.DataFrame:
    np.random.seed(42)
    modelo = Prophet(changepoint_prior_scale=flexibility, seasonality_mode=modo, interval_width=0.8,
                     yearly_seasonality=True, weekly_seasonality=True, daily_seasonality=False,
                     holidays=eventos(training["ds"].dt.year.min(), training["ds"].dt.year.max() + 1))
    future = pd.DataFrame({"ds": pd.date_range(training["ds"].max() + pd.Timedelta(days=1), periods=steps)})
    output = modelo.fit(training).predict(future)[["ds", "yhat", "yhat_lower", "yhat_upper"]]
    output[["yhat", "yhat_lower", "yhat_upper"]] = output[["yhat", "yhat_lower", "yhat_upper"]].clip(lower=0)
    # Baseline: average of the same weekday over the last 4 weeks.
    average = training["y"].to_numpy()[-4 * WEEK:].reshape(4, WEEK).mean(axis=0)
    output["baseline"] = [average[i % WEEK] for i in range(steps)]
    return output


def wape(real: pd.Series, previsto: pd.Series) -> float:
    return float((real - previsto).abs().sum() / real.abs().sum())


def run_test(series: pd.DataFrame, cutoffs: list[int], flexibility: float, modo: str) -> pd.DataFrame:
    parts = []
    for cutoff in cutoffs:
        p = predict(series.iloc[:cutoff], HORIZON, flexibility, modo)
        p["real"] = series["y"].iloc[cutoff:cutoff + HORIZON].to_numpy()
        p["origem"] = series["ds"].iloc[cutoff - 1]
        parts.append(p)
    return pd.concat(parts, ignore_index=True)


def run(pedidos: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    forecasts, metrics = [], {}
    for categoria, series in daily_series(pedidos).items():
        n = len(series)
        test = [n - HORIZON * i for i in range(TEST_CUTOFFS, 0, -1)]
        tuning = [test[0] - HORIZON * i for i in range(TUNING_CUTOFFS, 0, -1)]
        # Tuning uses only periods before the test.
        scores = {g: (lambda t: wape(t["real"], t["yhat"]))(run_test(series, tuning, *g)) for g in GRID}
        best = min(scores, key=scores.get)
        t = run_test(series, test, *best)
        metrics[categoria] = {
            "wape_prophet": round(wape(t["real"], t["yhat"]), 4),
            "wape_baseline": round(wape(t["real"], t["baseline"]), 4),
            "cobertura_intervalo_80": round(float(t["real"].between(t["yhat_lower"], t["yhat_upper"]).mean()), 4),
            "por_corte": [{"origem": str(o.date()), "prophet": round(wape(g["real"], g["yhat"]), 4),
                           "baseline": round(wape(g["real"], g["baseline"]), 4)} for o, g in t.groupby("origem")],
            "parametros": {"changepoint_prior_scale": best[0], "seasonality_mode": best[1]},
        }
        future = predict(series, HORIZON, *best).assign(real=np.nan, origem=series["ds"].iloc[-1])
        forecasts.append(pd.concat([t.assign(tipo="teste"), future.assign(tipo="futuro")]).assign(categoria=categoria))
    everything = pd.concat(forecasts, ignore_index=True).rename(columns={
        "ds": "data_prevista", "origem": "data_previsao", "yhat": "previsto",
        "yhat_lower": "limite_inferior", "yhat_upper": "limite_superior"})
    for c in ("data_prevista", "data_previsao"):
        everything[c] = everything[c].dt.strftime("%Y-%m-%d")
    return everything.assign(modelo_versao=VERSION).round(2), metrics


def main() -> None:
    banco = ROOT / "dados" / "loja.db"
    with connect(banco) as con:
        pedidos = pd.read_sql("SELECT data, categoria, valor FROM pedidos", con, parse_dates=["data"])
    forecasts, metrics = run(pedidos)
    with connect(banco) as con:
        forecasts.to_sql("previsoes_vendas", con, if_exists="replace", index=False)
    destination = ROOT / "avaliacao" / "resultado_vendas.json"
    destination.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    for c, m in metrics.items():
        print(f"{c}: Prophet error {m['wape_prophet']:.1%} | baseline {m['wape_baseline']:.1%} | "
              f"coverage {m['cobertura_intervalo_80']:.0%} | {m['parametros']}")


if __name__ == "__main__":
    main()
