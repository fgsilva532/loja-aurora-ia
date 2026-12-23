"""Resumo de uso da API e alerta de mudança nos dados. Execute: python -m loja_ia.monitoramento"""

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .banco import conectar
from .config import RAIZ

LIMITE_PSI = 0.2  # Regra prática comum: acima disso, investigue antes de confiar no modelo.


def psi(referencia: pd.Series, atual: pd.Series, faixas: int = 10) -> float:
    """Índice de estabilidade populacional: 0 significa distribuições iguais."""
    if referencia.dtype.kind in "iufb":
        cortes = np.unique(np.quantile(referencia, np.linspace(0, 1, faixas + 1)[1:-1]))
        a, b = np.searchsorted(cortes, referencia), np.searchsorted(cortes, atual)
        total = len(cortes) + 1
    else:
        nomes = {v: i for i, v in enumerate(sorted(set(referencia) | set(atual)))}
        a, b, total = referencia.map(nomes), atual.map(nomes), len(nomes)
    pa = np.clip(np.bincount(a, minlength=total) / len(referencia), 1e-4, None)
    pb = np.clip(np.bincount(b, minlength=total) / len(atual), 1e-4, None)
    return float(((pb - pa) * np.log(pb / pa)).sum())


def verificar_mudanca(referencia: pd.DataFrame, atual: pd.DataFrame) -> dict[str, dict]:
    resultado = {}
    for coluna in referencia.columns:
        valor = psi(referencia[coluna], atual[coluna])
        resultado[coluna] = {"psi": round(valor, 4), "alerta": valor > LIMITE_PSI}
    return resultado


def resumo_uso(banco: Path) -> dict:
    with conectar(banco) as con:
        m = pd.read_sql("SELECT * FROM metricas", con)
        util = con.execute("SELECT avg(util), count(*) FROM avaliacoes_usuario").fetchone()
    base = {"chamadas": len(m), "avaliacoes": util[1], "avaliacoes_positivas": util[0]}
    if m.empty:
        return base
    respondidas = m["respondida"].dropna()
    return base | {
        "taxa_erro_servidor": round(float((m["status"] >= 500).mean()), 4),
        "latencia_ms_p50": round(float(m["latencia_ms"].quantile(0.5)), 1),
        "latencia_ms_p95": round(float(m["latencia_ms"].quantile(0.95)), 1),
        "taxa_respondida": round(float(respondidas.mean()), 4) if len(respondidas) else None,
        "tokens": int(m["tokens"].fillna(0).sum()),
        "por_modelo": {
            nome: {"chamadas": len(g), "taxa_respondida": round(float(g["respondida"].mean()), 4),
                   "latencia_ms_p50": round(float(g["latencia_ms"].quantile(0.5)), 1)}
            for nome, g in m.dropna(subset=["modelo"]).groupby("modelo")},
    }


def main() -> None:
    banco = RAIZ / "dados" / "loja.db"
    with conectar(banco) as con:
        referencia = pd.read_sql("SELECT * FROM referencia_atributos", con)
        atual = pd.read_sql("SELECT * FROM atributos_atuais", con).drop(columns="cliente_id")
    mudanca = verificar_mudanca(referencia, atual)
    relatorio = {"uso": resumo_uso(banco), "mudanca_nos_dados": mudanca,
                 "alerta": any(v["alerta"] for v in mudanca.values())}
    print(json.dumps(relatorio, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
