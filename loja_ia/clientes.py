"""Classifica clientes com risco de não comprar nos próximos 90 dias.

Execute: python -m loja_ia.clientes
"""

import json
from importlib.metadata import version

import joblib
import numpy as np
import pandas as pd
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, precision_score, recall_score, roc_auc_score
from sklearn.model_selection import GridSearchCV
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .banco import conectar
from .config import RAIZ

JANELA = pd.Timedelta(days=90)
COLUNAS = ["recencia", "ritmo", "atraso_relativo", "compras_90", "compras_365", "atrasos_recentes", "reclamacoes_recentes"]
MEIA_VIDA = 60  # dias até um problema de entrega pesar a metade
# Premissas fictícias para escolher o limiar; troque pelos números do negócio.
CUSTO_CONTATO, GANHO_RETENCAO, CHANCE_RETER = 12.0, 120.0, 0.25
VERSAO = "risco-2"


def atributos(clientes: pd.DataFrame, pedidos: pd.DataFrame, corte: pd.Timestamp) -> pd.DataFrame:
    """Usa só o que já se sabia na data de corte. Inclui quem comprou nos 180 dias anteriores."""
    antes = pedidos[pedidos["data"] < corte]
    dias = (corte - antes["data"]).dt.days
    # Atraso e reclamação só são conhecidos depois da data prevista de entrega.
    espera = (corte - antes["entrega_prevista"]).dt.days
    peso = np.where(espera > 0, 0.5 ** (espera / MEIA_VIDA), 0.0)
    g = antes.assign(
        dias=dias, c90=dias <= 90, c365=dias <= 365,
        atraso=(antes["atraso_dias"] > 0) * peso, reclamacao=(antes["reclamou"] > 0) * peso,
    ).groupby("cliente_id").agg(
        recencia=("dias", "min"), primeira=("dias", "max"), total=("dias", "size"), compras_90=("c90", "sum"),
        compras_365=("c365", "sum"), atrasos_recentes=("atraso", "sum"), reclamacoes_recentes=("reclamacao", "sum"))
    x = g[(g["recencia"] <= 180) & g.index.isin(clientes["cliente_id"])].copy()
    # Compras por dia de cada cliente. Os números somados evitam extremos em quem tem pouca história.
    x["ritmo"] = (x["total"] + 1) / (x["primeira"] + 60)
    # Um silêncio de 40 dias preocupa em quem compra toda semana, mas não em quem compra duas vezes por ano.
    x["atraso_relativo"] = x["recencia"] * x["ritmo"]
    return x[COLUNAS]


def alvo(x: pd.DataFrame, pedidos: pd.DataFrame, corte: pd.Timestamp) -> np.ndarray:
    depois = pedidos[(pedidos["data"] >= corte) & (pedidos["data"] < corte + JANELA)]
    return (~x.index.isin(depois["cliente_id"])).astype(int)


def conjunto(clientes: pd.DataFrame, pedidos: pd.DataFrame, cortes: list[pd.Timestamp]) -> tuple:
    xs = [atributos(clientes, pedidos, c) for c in cortes]
    y = np.concatenate([alvo(x, pedidos, c) for x, c in zip(xs, cortes)])
    grupo = np.concatenate([np.full(len(x), i) for i, x in enumerate(xs)])
    return pd.concat(xs), y, grupo


def ganho(y: np.ndarray, p: np.ndarray, limiar: float) -> float:
    contato = p >= limiar
    return float((contato & (y == 1)).sum() * GANHO_RETENCAO * CHANCE_RETER - contato.sum() * CUSTO_CONTATO)


def treinar(clientes: pd.DataFrame, pedidos: pd.DataFrame) -> tuple[Pipeline, float, dict, pd.DataFrame]:
    fim = pedidos["data"].max() + pd.Timedelta(days=1)
    teste, validacao = fim - JANELA, fim - 2 * JANELA
    # Um corte por mês, com pelo menos 9 meses de história e com o resultado conhecido antes da validação.
    treino = [c for i in range(24) if (c := validacao - JANELA - i * pd.Timedelta(days=30))
              >= pedidos["data"].min() + pd.Timedelta(days=270)][::-1]
    xt, yt, grupo = conjunto(clientes, pedidos, treino)
    xv, yv, _ = conjunto(clientes, pedidos, [validacao])
    xs, ys, _ = conjunto(clientes, pedidos, [teste])

    grade = [
        {"modelo": [LogisticRegression(max_iter=1000)], "modelo__alpha": [0.1, 1.0, 10.0, 100.0]},
        {"modelo": [HistGradientBoostingClassifier(random_state=42, learning_rate=0.03)],
         "modelo__max_iter": [100, 150, 200], "modelo__max_leaf_nodes": [4, 7, 15], "modelo__min_samples_leaf": [20, 60]},
    ]
    # Cada divisão treina no passado e mede em um corte futuro, com 90 dias de distância para o alvo não vazar.
    divisoes = [(np.flatnonzero(grupo <= n - 3), np.flatnonzero(grupo == n))
                for n in range(len(treino) - 1, len(treino) - 8, -3)]
    busca = GridSearchCV(Pipeline([("escala", StandardScaler()), ("modelo", LogisticRegression())]), grade,
                         scoring="average_precision", cv=divisoes, n_jobs=-1).fit(xt, yt)
    modelo = busca.best_estimator_

    limiares = np.linspace(0.05, 0.95, 91)
    pv = modelo.predict_proba(xv)[:, 1]
    limiar = float(limiares[np.argmax([ganho(yv, pv, t) for t in limiares])])

    candidatos = {
        "modelo": modelo.predict_proba(xs)[:, 1],
        "so_recencia": LogisticRegression().fit(xt[["recencia"]], yt).predict_proba(xs[["recencia"]])[:, 1],
        "sem_modelo": DummyClassifier().fit(xt, yt).predict_proba(xs)[:, 1],
    }
    p = candidatos["modelo"]
    metricas = {
        "corte_teste": str(teste.date()), "clientes_teste": len(ys), "taxa_real": round(float(ys.mean()), 4),
        "comparacao": {n: {"pr_auc": round(average_precision_score(ys, q), 4), "roc_auc": round(roc_auc_score(ys, q), 4),
                           "brier": round(brier_score_loss(ys, q), 4)} for n, q in candidatos.items()},
        "limiar": round(limiar, 2), "precisao": round(precision_score(ys, p >= limiar), 4),
        "recall": round(recall_score(ys, p >= limiar), 4),
        "ganho_estimado": {"modelo": ganho(ys, p, limiar), "contatar_todos": ganho(ys, p, 0.0), "nenhum": 0.0},
        "premissas": {"custo_contato": CUSTO_CONTATO, "ganho_retencao": GANHO_RETENCAO, "chance_reter": CHANCE_RETER},
        "escolhido": type(modelo[-1]).__name__,
        "parametros": {k: v for k, v in busca.best_params_.items() if k != "modelo"},
    }
    return modelo, limiar, metricas, xt


def main() -> None:
    banco = RAIZ / "dados" / "loja.db"
    with conectar(banco) as con:
        clientes = pd.read_sql("SELECT cliente_id, pais, cadastro FROM clientes", con, parse_dates=["cadastro"])
        pedidos = pd.read_sql("SELECT * FROM pedidos", con, parse_dates=["data", "entrega_prevista"])
    modelo, limiar, metricas, referencia = treinar(clientes, pedidos)

    corte = pedidos["data"].max() + pd.Timedelta(days=1)
    atual = atributos(clientes, pedidos, corte)
    risco = pd.DataFrame({"cliente_id": atual.index, "probabilidade": modelo.predict_proba(atual)[:, 1].round(4)})
    risco["alto_risco"] = (risco["probabilidade"] >= limiar).astype(int)
    risco["data_calculo"] = corte.strftime("%Y-%m-%d")
    risco["modelo_versao"] = VERSAO
    with conectar(banco) as con:
        risco.to_sql("risco_clientes", con, if_exists="replace", index=False)
        referencia.to_sql("referencia_atributos", con, if_exists="replace", index=False)
        atual.reset_index().to_sql("atributos_atuais", con, if_exists="replace", index=False)

    pasta = RAIZ / "modelos"
    pasta.mkdir(exist_ok=True)
    joblib.dump({"modelo": modelo, "limiar": limiar, "versao": VERSAO, "metricas": metricas,
                 "bibliotecas": {b: version(b) for b in ("scikit-learn", "pandas", "numpy")}}, pasta / "risco.joblib")
    destino = RAIZ / "avaliacao" / "resultado_clientes.json"
    destino.write_text(json.dumps(metricas, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(metricas, ensure_ascii=False, indent=2))
    print(f"{risco['alto_risco'].sum()} de {len(risco)} clientes ativos em alto risco")


if __name__ == "__main__":
    main()
