"""API usage summary and data drift alert. Run: python -m store_ai.monitoring"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .database import connect
from .config import ROOT

PSI_LIMIT = 0.2  # Common rule of thumb: above this, investigate before trusting the model.


def psi(reference: pd.Series, current: pd.Series, bins: int = 10) -> float:
    """Population stability index: 0 means equal distributions."""
    if reference.dtype.kind in "iufb":
        cutoffs = np.unique(np.quantile(reference, np.linspace(0, 1, bins + 1)[1:-1]))
        a, b = np.searchsorted(cutoffs, reference), np.searchsorted(cutoffs, current)
        total = len(cutoffs) + 1
    else:
        names = {v: i for i, v in enumerate(sorted(set(reference) | set(current)))}
        a, b, total = reference.map(names), current.map(names), len(names)
    pa = np.clip(np.bincount(a, minlength=total) / len(reference), 1e-4, None)
    pb = np.clip(np.bincount(b, minlength=total) / len(current), 1e-4, None)
    return float(((pb - pa) * np.log(pb / pa)).sum())


def check_drift(reference: pd.DataFrame, current: pd.DataFrame) -> dict[str, dict]:
    result = {}
    for column in reference.columns:
        value = psi(reference[column], current[column])
        result[column] = {"psi": round(value, 4), "alert": value > PSI_LIMIT}
    return result


def usage_summary(db: Path) -> dict:
    with connect(db) as con:
        m = pd.read_sql("SELECT * FROM metrics", con)
        helpful = con.execute("SELECT avg(helpful), count(*) FROM feedback").fetchone()
    base = {"calls": len(m), "feedback_count": helpful[1], "positive_feedback": helpful[0]}
    if m.empty:
        return base
    answered = m["answered"].dropna()
    return base | {
        "server_error_rate": round(float((m["status"] >= 500).mean()), 4),
        "latency_ms_p50": round(float(m["latency_ms"].quantile(0.5)), 1),
        "latency_ms_p95": round(float(m["latency_ms"].quantile(0.95)), 1),
        "answered_rate": round(float(answered.mean()), 4) if len(answered) else None,
        "tokens": int(m["tokens"].fillna(0).sum()),
        "by_model": {
            name: {"calls": len(g), "answered_rate": round(float(g["answered"].mean()), 4),
                   "latency_ms_p50": round(float(g["latency_ms"].quantile(0.5)), 1)}
            for name, g in m.dropna(subset=["model"]).groupby("model")},
    }


def main() -> None:
    db = ROOT / "dados" / "store.db"
    with connect(db) as con:
        reference = pd.read_sql("SELECT * FROM reference_features", con)
        current = pd.read_sql("SELECT * FROM current_features", con).drop(columns="customer_id")
    drift = check_drift(reference, current)
    report = {"usage": usage_summary(db), "data_drift": drift,
                 "alert": any(v["alert"] for v in drift.values())}
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
