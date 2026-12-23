"""Previsão diária de receita com Prophet, comparada com a média das 4 semanas anteriores.

Execute: python -m loja_ia.vendas
"""

import json
import logging
from itertools import product

import numpy as np
import pandas as pd
from prophet import Prophet

from .banco import conectar
from .config import RAIZ

logging.getLogger("cmdstanpy").setLevel(logging.WARNING)
HORIZONTE, SEMANA = 28, 7
CORTES_TESTE, CORTES_AJUSTE = 4, 3
VERSAO = "prophet-1"
GRADE = list(product([0.01, 0.05, 0.2], ["additive", "multiplicative"]))


def series_diarias(pedidos: pd.DataFrame) -> dict[str, pd.DataFrame]:
    dias = pd.date_range(pedidos["data"].min(), pedidos["data"].max(), name="ds")
    tabela = pedidos.pivot_table(index="data", columns="categoria", values="valor", aggfunc="sum")
    tabela = tabela.reindex(dias).fillna(0.0)
    tabela["Total"] = tabela.sum(axis=1)
    return {c: tabela[c].rename("y").reset_index() for c in tabela.columns}


def eventos(inicio: int, fim: int) -> pd.DataFrame:
    """Datas comerciais conhecidas com antecedência, por isso podem entrar no modelo."""
    linhas = []
    for ano in range(inicio, fim + 1):
        sexta = pd.Timestamp(ano, 11, 1) + pd.offsets.WeekOfMonth(week=3, weekday=4)
        linhas.append({"holiday": "black_friday", "ds": sexta, "lower_window": -1, "upper_window": 3})
        linhas.append({"holiday": "natal", "ds": pd.Timestamp(ano, 12, 23), "lower_window": -18, "upper_window": 0})
    return pd.DataFrame(linhas)


def prever(treino: pd.DataFrame, passos: int, flexibilidade: float, modo: str) -> pd.DataFrame:
    np.random.seed(42)
    modelo = Prophet(changepoint_prior_scale=flexibilidade, seasonality_mode=modo, interval_width=0.8,
                     yearly_seasonality=True, weekly_seasonality=True, daily_seasonality=False,
                     holidays=eventos(treino["ds"].dt.year.min(), treino["ds"].dt.year.max() + 1))
    futuro = pd.DataFrame({"ds": pd.date_range(treino["ds"].max() + pd.Timedelta(days=1), periods=passos)})
    saida = modelo.fit(treino).predict(futuro)[["ds", "yhat", "yhat_lower", "yhat_upper"]]
    saida[["yhat", "yhat_lower", "yhat_upper"]] = saida[["yhat", "yhat_lower", "yhat_upper"]].clip(lower=0)
    # Baseline: média do mesmo dia da semana nas últimas 4 semanas.
    media = treino["y"].to_numpy()[-4 * SEMANA:].reshape(4, SEMANA).mean(axis=0)
    saida["baseline"] = [media[i % SEMANA] for i in range(passos)]
    return saida


def wape(real: pd.Series, previsto: pd.Series) -> float:
    return float((real - previsto).abs().sum() / real.abs().sum())


def testar(serie: pd.DataFrame, cortes: list[int], flexibilidade: float, modo: str) -> pd.DataFrame:
    partes = []
    for corte in cortes:
        p = prever(serie.iloc[:corte], HORIZONTE, flexibilidade, modo)
        p["real"] = serie["y"].iloc[corte:corte + HORIZONTE].to_numpy()
        p["origem"] = serie["ds"].iloc[corte - 1]
        partes.append(p)
    return pd.concat(partes, ignore_index=True)


def executar(pedidos: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    previsoes, metricas = [], {}
    for categoria, serie in series_diarias(pedidos).items():
        n = len(serie)
        teste = [n - HORIZONTE * i for i in range(CORTES_TESTE, 0, -1)]
        ajuste = [teste[0] - HORIZONTE * i for i in range(CORTES_AJUSTE, 0, -1)]
        # O ajuste usa só períodos anteriores ao teste.
        notas = {g: (lambda t: wape(t["real"], t["yhat"]))(testar(serie, ajuste, *g)) for g in GRADE}
        melhor = min(notas, key=notas.get)
        t = testar(serie, teste, *melhor)
        metricas[categoria] = {
            "wape_prophet": round(wape(t["real"], t["yhat"]), 4),
            "wape_baseline": round(wape(t["real"], t["baseline"]), 4),
            "cobertura_intervalo_80": round(float(t["real"].between(t["yhat_lower"], t["yhat_upper"]).mean()), 4),
            "por_corte": [{"origem": str(o.date()), "prophet": round(wape(g["real"], g["yhat"]), 4),
                           "baseline": round(wape(g["real"], g["baseline"]), 4)} for o, g in t.groupby("origem")],
            "parametros": {"changepoint_prior_scale": melhor[0], "seasonality_mode": melhor[1]},
        }
        futuro = prever(serie, HORIZONTE, *melhor).assign(real=np.nan, origem=serie["ds"].iloc[-1])
        previsoes.append(pd.concat([t.assign(tipo="teste"), futuro.assign(tipo="futuro")]).assign(categoria=categoria))
    tudo = pd.concat(previsoes, ignore_index=True).rename(columns={
        "ds": "data_prevista", "origem": "data_previsao", "yhat": "previsto",
        "yhat_lower": "limite_inferior", "yhat_upper": "limite_superior"})
    for c in ("data_prevista", "data_previsao"):
        tudo[c] = tudo[c].dt.strftime("%Y-%m-%d")
    return tudo.assign(modelo_versao=VERSAO).round(2), metricas


def main() -> None:
    banco = RAIZ / "dados" / "loja.db"
    with conectar(banco) as con:
        pedidos = pd.read_sql("SELECT data, categoria, valor FROM pedidos", con, parse_dates=["data"])
    previsoes, metricas = executar(pedidos)
    with conectar(banco) as con:
        previsoes.to_sql("previsoes_vendas", con, if_exists="replace", index=False)
    destino = RAIZ / "avaliacao" / "resultado_vendas.json"
    destino.write_text(json.dumps(metricas, ensure_ascii=False, indent=2), encoding="utf-8")
    for c, m in metricas.items():
        print(f"{c}: erro Prophet {m['wape_prophet']:.1%} | baseline {m['wape_baseline']:.1%} | "
              f"cobertura {m['cobertura_intervalo_80']:.0%} | {m['parametros']}")


if __name__ == "__main__":
    main()
