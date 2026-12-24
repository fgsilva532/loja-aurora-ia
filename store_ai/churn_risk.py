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
COLUMNS = ["recency", "pace", "relative_silence", "purchases_90", "purchases_365", "recent_delays", "recent_complaints"]
HALF_LIFE = 60  # days until a delivery problem weighs half as much
# Fictitious assumptions for choosing the threshold; replace them with the real business numbers.
CONTACT_COST, RETENTION_GAIN, RETENTION_CHANCE = 12.0, 120.0, 0.25
VERSION = "churn-2"


def features(customers: pd.DataFrame, orders: pd.DataFrame, cutoff: pd.Timestamp) -> pd.DataFrame:
    """Uses only what was known at the cutoff date. Includes whoever bought in the previous 180 days."""
    before = orders[orders["date"] < cutoff]
    days = (cutoff - before["date"]).dt.days
    # Delay and complaint are only known after the expected delivery date.
    waiting = (cutoff - before["expected_delivery"]).dt.days
    weight = np.where(waiting > 0, 0.5 ** (waiting / HALF_LIFE), 0.0)
    g = before.assign(
        days=days, c90=days <= 90, c365=days <= 365,
        delay=(before["delay_days"] > 0) * weight, complaint=(before["complained"] > 0) * weight,
    ).groupby("customer_id").agg(
        recency=("days", "min"), first=("days", "max"), total=("days", "size"), purchases_90=("c90", "sum"),
        purchases_365=("c365", "sum"), recent_delays=("delay", "sum"), recent_complaints=("complaint", "sum"))
    x = g[(g["recency"] <= 180) & g.index.isin(customers["customer_id"])].copy()
    # Purchases per day for each customer. The added numbers avoid extremes for those with little history.
    x["pace"] = (x["total"] + 1) / (x["first"] + 60)
    # A 40-day silence is worrying in someone who buys every week, but not in someone who buys twice a year.
    x["relative_silence"] = x["recency"] * x["pace"]
    return x[COLUMNS]


def target(x: pd.DataFrame, orders: pd.DataFrame, cutoff: pd.Timestamp) -> np.ndarray:
    after = orders[(orders["date"] >= cutoff) & (orders["date"] < cutoff + WINDOW)]
    return (~x.index.isin(after["customer_id"])).astype(int)


def dataset(customers: pd.DataFrame, orders: pd.DataFrame, cutoffs: list[pd.Timestamp]) -> tuple:
    xs = [features(customers, orders, c) for c in cutoffs]
    y = np.concatenate([target(x, orders, c) for x, c in zip(xs, cutoffs)])
    group = np.concatenate([np.full(len(x), i) for i, x in enumerate(xs)])
    return pd.concat(xs), y, group


def gain(y: np.ndarray, p: np.ndarray, threshold: float) -> float:
    contact = p >= threshold
    return float((contact & (y == 1)).sum() * RETENTION_GAIN * RETENTION_CHANCE - contact.sum() * CONTACT_COST)


def train(customers: pd.DataFrame, orders: pd.DataFrame) -> tuple[Pipeline, float, dict, pd.DataFrame]:
    end = orders["date"].max() + pd.Timedelta(days=1)
    test, validation = end - WINDOW, end - 2 * WINDOW
    # One cutoff per month, with at least 9 months of history and the outcome known before the validation.
    training = [c for i in range(24) if (c := validation - WINDOW - i * pd.Timedelta(days=30))
              >= orders["date"].min() + pd.Timedelta(days=270)][::-1]
    xt, yt, group = dataset(customers, orders, training)
    xv, yv, _ = dataset(customers, orders, [validation])
    xs, ys, _ = dataset(customers, orders, [test])

    grid = [
        {"model": [LogisticRegression(max_iter=1000)], "model__alpha": [0.1, 1.0, 10.0, 100.0]},
        {"model": [HistGradientBoostingClassifier(random_state=42, learning_rate=0.03)],
         "model__max_iter": [100, 150, 200], "model__max_leaf_nodes": [4, 7, 15], "model__min_samples_leaf": [20, 60]},
    ]
    # Each split trains on the past and measures on a future cutoff, 90 days apart so the target does not leak.
    splits = [(np.flatnonzero(group <= n - 3), np.flatnonzero(group == n))
                for n in range(len(training) - 1, len(training) - 8, -3)]
    search = GridSearchCV(Pipeline([("scale", StandardScaler()), ("model", LogisticRegression())]), grid,
                         scoring="average_precision", cv=splits, n_jobs=-1).fit(xt, yt)
    model = search.best_estimator_

    thresholds = np.linspace(0.05, 0.95, 91)
    pv = model.predict_proba(xv)[:, 1]
    threshold = float(thresholds[np.argmax([gain(yv, pv, t) for t in thresholds])])

    candidates = {
        "model": model.predict_proba(xs)[:, 1],
        "recency_only": LogisticRegression().fit(xt[["recency"]], yt).predict_proba(xs[["recency"]])[:, 1],
        "no_model": DummyClassifier().fit(xt, yt).predict_proba(xs)[:, 1],
    }
    p = candidates["model"]
    metrics = {
        "test_cutoff": str(test.date()), "test_customers": len(ys), "actual_rate": round(float(ys.mean()), 4),
        "comparison": {n: {"pr_auc": round(average_precision_score(ys, q), 4), "roc_auc": round(roc_auc_score(ys, q), 4),
                           "brier": round(brier_score_loss(ys, q), 4)} for n, q in candidates.items()},
        "threshold": round(threshold, 2), "precision": round(precision_score(ys, p >= threshold), 4),
        "recall": round(recall_score(ys, p >= threshold), 4),
        "estimated_gain": {"model": gain(ys, p, threshold), "contact_everyone": gain(ys, p, 0.0), "nobody": 0.0},
        "assumptions": {"contact_cost": CONTACT_COST, "retention_gain": RETENTION_GAIN, "retention_chance": RETENTION_CHANCE},
        "chosen": type(model[-1]).__name__,
        "parameters": {k: v for k, v in search.best_params_.items() if k != "model"},
    }
    return model, threshold, metrics, xt


def main() -> None:
    db = ROOT / "dados" / "store.db"
    with connect(db) as con:
        customers = pd.read_sql("SELECT customer_id, country, registered_on FROM customers", con, parse_dates=["registered_on"])
        orders = pd.read_sql("SELECT * FROM orders", con, parse_dates=["date", "expected_delivery"])
    model, threshold, metrics, reference = train(customers, orders)

    cutoff = orders["date"].max() + pd.Timedelta(days=1)
    current = features(customers, orders, cutoff)
    risk = pd.DataFrame({"customer_id": current.index, "probability": model.predict_proba(current)[:, 1].round(4)})
    risk["high_risk"] = (risk["probability"] >= threshold).astype(int)
    risk["calculated_on"] = cutoff.strftime("%Y-%m-%d")
    risk["model_version"] = VERSION
    with connect(db) as con:
        risk.to_sql("churn_risk", con, if_exists="replace", index=False)
        reference.to_sql("reference_features", con, if_exists="replace", index=False)
        current.reset_index().to_sql("current_features", con, if_exists="replace", index=False)

    folder = ROOT / "modelos"
    folder.mkdir(exist_ok=True)
    joblib.dump({"model": model, "threshold": threshold, "version": VERSION, "metrics": metrics,
                 "libraries": {b: version(b) for b in ("scikit-learn", "pandas", "numpy")}}, folder / "churn.joblib")
    destination = ROOT / "avaliacao" / "resultado_clientes.json"
    destination.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    print(f"{risk['high_risk'].sum()} of {len(risk)} active customers at high risk")


if __name__ == "__main__":
    main()
