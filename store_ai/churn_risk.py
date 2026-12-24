"""Classifies customers at risk of not buying in the next 90 days.

Run: python -m store_ai.churn_risk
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

from .database import connect
from .config import ROOT

WINDOW = pd.Timedelta(days=90)
COLUMNS = ["recencia", "ritmo", "atraso_relativo", "compras_90", "compras_365", "atrasos_recentes", "reclamacoes_recentes"]
HALF_LIFE = 60  # days until a delivery problem weighs half as much
# Fictitious assumptions for choosing the threshold; replace them with the real business numbers.
CONTACT_COST, RETENTION_GAIN, RETENTION_CHANCE = 12.0, 120.0, 0.25
VERSION = "risco-2"


def features(clientes: pd.DataFrame, pedidos: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    """Uses only what was known at the cutoff date. Includes whoever bought in the previous 180 days."""
    before = pedidos[pedidos["data"] < cutoff]
    dias = (cutoff - before["data"]).dt.days
    # Delay and complaint are only known after the expected delivery date.
    waiting = (cutoff - before["entrega_prevista"]).dt.days
    weight = np.where(waiting > 0, 0.5 ** (waiting / HALF_LIFE), 0.0)
    g = before.assign(
        dias=dias, c90=dias <= 90, c365=dias <= 365,
        atraso=(before["atraso_dias"] > 0) * weight, reclamacao=(before["reclamou"] > 0) * weight,
    ).groupby("cliente_id").agg(
        recencia=("dias", "min"), primeira=("dias", "max"), total=("dias", "size"), compras_90=("c90", "sum"),
        compras_365=("c365", "sum"), atrasos_recentes=("atraso", "sum"), reclamacoes_recentes=("reclamacao", "sum"))
    x = g[(g["recencia"] <= 180) & g.index.isin(clientes["cliente_id"])].copy()
    # Purchases per day for each customer. The added numbers avoid extremes for those with little history.
    x["ritmo"] = (x["total"] + 1) / (x["primeira"] + 60)
    # A 40-day silence is worrying in someone who buys every week, but not in someone who buys twice a year.
    x["atraso_relativo"] = x["recencia"] * x["ritmo"]
    return x[COLUMNS]


def target(x: pd.DataFrame, pedidos: pd.DataFrame, cutoff: pd.Timestamp) -> np.ndarray:
    after = pedidos[(pedidos["data"] >= cutoff) & (pedidos["data"] < cutoff + WINDOW)]
    return (~x.index.isin(after["cliente_id"])).astype(int)


def dataset(clientes: pd.DataFrame, pedidos: pd.DataFrame, cutoffs: list[pd.Timestamp]) -> tuple:
    xs = [features(clientes, pedidos, c) for c in cutoffs]
    y = np.concatenate([target(x, pedidos, c) for x, c in zip(xs, cutoffs)])
    group = np.concatenate([np.full(len(x), i) for i, x in enumerate(xs)])
    return pd.concat(xs), y, group


def gain(y: np.ndarray, p: np.ndarray, threshold: float) -> float:
    contact = p >= threshold
    return float((contact & (y == 1)).sum() * RETENTION_GAIN * RETENTION_CHANCE - contact.sum() * CONTACT_COST)


def train(clientes: pd.DataFrame, pedidos: pd.DataFrame) -> tuple[Pipeline, float, dict, pd.DataFrame]:
    end = pedidos["data"].max() + pd.Timedelta(days=1)
    test, validation = end - WINDOW, end - 2 * WINDOW
    # One cutoff per month, with at least 9 months of history and the outcome known before the validation.
    training = [c for i in range(24) if (c := validation - WINDOW - i * pd.Timedelta(days=30))
              >= pedidos["data"].min() + pd.Timedelta(days=270)][::-1]
    xt, yt, group = dataset(clientes, pedidos, training)
    xv, yv, _ = dataset(clientes, pedidos, [validation])
    xs, ys, _ = dataset(clientes, pedidos, [test])

    grid = [
        {"modelo": [LogisticRegression(max_iter=1000)], "modelo__alpha": [0.1, 1.0, 10.0, 100.0]},
        {"modelo": [HistGradientBoostingClassifier(random_state=42, learning_rate=0.03)],
         "modelo__max_iter": [100, 150, 200], "modelo__max_leaf_nodes": [4, 7, 15], "modelo__min_samples_leaf": [20, 60]},
    ]
    # Each split trains on the past and measures on a future cutoff, 90 days apart so the target does not leak.
    splits = [(np.flatnonzero(group <= n - 3), np.flatnonzero(group == n))
                for n in range(len(training) - 1, len(training) - 8, -3)]
    search = GridSearchCV(Pipeline([("escala", StandardScaler()), ("modelo", LogisticRegression())]), grid,
                         scoring="average_precision", cv=splits, n_jobs=-1).fit(xt, yt)
    modelo = search.best_estimator_

    thresholds = np.linspace(0.05, 0.95, 91)
    pv = modelo.predict_proba(xv)[:, 1]
    threshold = float(thresholds[np.argmax([gain(yv, pv, t) for t in thresholds])])

    candidates = {
        "modelo": modelo.predict_proba(xs)[:, 1],
        "so_recencia": LogisticRegression().fit(xt[["recencia"]], yt).predict_proba(xs[["recencia"]])[:, 1],
        "sem_modelo": DummyClassifier().fit(xt, yt).predict_proba(xs)[:, 1],
    }
    p = candidates["modelo"]
    metrics = {
        "corte_teste": str(test.date()), "clientes_teste": len(ys), "taxa_real": round(float(ys.mean()), 4),
        "comparacao": {n: {"pr_auc": round(average_precision_score(ys, q), 4), "roc_auc": round(roc_auc_score(ys, q), 4),
                           "brier": round(brier_score_loss(ys, q), 4)} for n, q in candidates.items()},
        "limiar": round(threshold, 2), "precisao": round(precision_score(ys, p >= threshold), 4),
        "recall": round(recall_score(ys, p >= threshold), 4),
        "ganho_estimado": {"modelo": gain(ys, p, threshold), "contatar_todos": gain(ys, p, 0.0), "nenhum": 0.0},
        "premissas": {"custo_contato": CONTACT_COST, "ganho_retencao": RETENTION_GAIN, "chance_reter": RETENTION_CHANCE},
        "escolhido": type(modelo[-1]).__name__,
        "parametros": {k: v for k, v in search.best_params_.items() if k != "modelo"},
    }
    return modelo, threshold, metrics, xt


def main() -> None:
    banco = ROOT / "dados" / "loja.db"
    with connect(banco) as con:
        clientes = pd.read_sql("SELECT cliente_id, pais, cadastro FROM clientes", con, parse_dates=["cadastro"])
        pedidos = pd.read_sql("SELECT * FROM pedidos", con, parse_dates=["data", "entrega_prevista"])
    modelo, threshold, metrics, reference = train(clientes, pedidos)

    cutoff = pedidos["data"].max() + pd.Timedelta(days=1)
    current = features(clientes, pedidos, cutoff)
    risk = pd.DataFrame({"cliente_id": current.index, "probabilidade": modelo.predict_proba(current)[:, 1].round(4)})
    risk["alto_risco"] = (risk["probabilidade"] >= threshold).astype(int)
    risk["data_calculo"] = cutoff.strftime("%Y-%m-%d")
    risk["modelo_versao"] = VERSION
    with connect(banco) as con:
        risk.to_sql("risco_clientes", con, if_exists="replace", index=False)
        reference.to_sql("referencia_atributos", con, if_exists="replace", index=False)
        current.reset_index().to_sql("atributos_atuais", con, if_exists="replace", index=False)

    folder = ROOT / "modelos"
    folder.mkdir(exist_ok=True)
    joblib.dump({"modelo": modelo, "limiar": threshold, "versao": VERSION, "metricas": metrics,
                 "bibliotecas": {b: version(b) for b in ("scikit-learn", "pandas", "numpy")}}, folder / "risco.joblib")
    destination = ROOT / "avaliacao" / "resultado_clientes.json"
    destination.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    print(f"{risk['alto_risco'].sum()} of {len(risk)} active customers at high risk")


if __name__ == "__main__":
    main()
