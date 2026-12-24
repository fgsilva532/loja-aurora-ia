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
        valor = psi(reference[column], current[column])
        result[column] = {"psi": round(valor, 4), "alerta": valor > PSI_LIMIT}
    return result


def usage_summary(banco: Path) -> dict:
    with connect(banco) as con:
        m = pd.read_sql("SELECT * FROM metricas", con)
        util = con.execute("SELECT avg(util), count(*) FROM avaliacoes_usuario").fetchone()
    base = {"chamadas": len(m), "avaliacoes": util[1], "avaliacoes_positivas": util[0]}
    if m.empty:
        return base
    answered = m["respondida"].dropna()
    return base | {
        "taxa_erro_servidor": round(float((m["status"] >= 500).mean()), 4),
        "latencia_ms_p50": round(float(m["latencia_ms"].quantile(0.5)), 1),
        "latencia_ms_p95": round(float(m["latencia_ms"].quantile(0.95)), 1),
        "taxa_respondida": round(float(answered.mean()), 4) if len(answered) else None,
        "tokens": int(m["tokens"].fillna(0).sum()),
        "por_modelo": {
            name: {"chamadas": len(g), "taxa_respondida": round(float(g["respondida"].mean()), 4),
                   "latencia_ms_p50": round(float(g["latencia_ms"].quantile(0.5)), 1)}
            for name, g in m.dropna(subset=["modelo"]).groupby("modelo")},
    }


def main() -> None:
    banco = ROOT / "dados" / "loja.db"
    with connect(banco) as con:
        reference = pd.read_sql("SELECT * FROM referencia_atributos", con)
        current = pd.read_sql("SELECT * FROM atributos_atuais", con).drop(columns="cliente_id")
    drift = check_drift(reference, current)
    report = {"uso": usage_summary(banco), "mudanca_nos_dados": drift,
                 "alerta": any(v["alerta"] for v in drift.values())}
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
