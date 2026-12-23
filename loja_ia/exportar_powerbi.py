"""Gera as tabelas para o Power BI, sem nome, documento, e-mail ou telefone.

Execute: python -m loja_ia.exportar_powerbi
"""

from pathlib import Path

import pandas as pd

from .banco import conectar
from .config import RAIZ


def exportar(banco: Path, pasta: Path) -> dict[str, int]:
    with conectar(banco) as con:
        pedidos = pd.read_sql("SELECT pedido_id, cliente_id, data, categoria, valor, atraso_dias, status FROM pedidos", con)
        previsoes = pd.read_sql("SELECT * FROM previsoes_vendas", con)
        tabelas = {
            "d_cliente": pd.read_sql("SELECT cliente_id, pais, cadastro FROM clientes", con),
            "d_categoria": pd.DataFrame({"categoria": sorted(pedidos["categoria"].unique())}),
            "f_pedidos": pedidos,
            # O total tem modelo próprio e fica separado para não ser somado às categorias.
            "f_previsao_categoria": previsoes[previsoes["categoria"] != "Total"],
            "f_previsao_total": previsoes[previsoes["categoria"] == "Total"].drop(columns="categoria"),
            "f_risco_cliente": pd.read_sql("SELECT * FROM risco_clientes", con),
        }
    dias = pd.date_range(pedidos["data"].min(), previsoes["data_prevista"].max())
    tabelas["d_calendario"] = pd.DataFrame({
        "data": dias.strftime("%Y-%m-%d"), "ano": dias.year, "mes": dias.month,
        "ano_mes": dias.strftime("%Y-%m"), "dia_semana": dias.day_of_week + 1})
    pasta.mkdir(parents=True, exist_ok=True)
    for nome, tabela in tabelas.items():
        tabela.to_csv(pasta / f"{nome}.csv", index=False, encoding="utf-8")
    return {n: len(t) for n, t in tabelas.items()}


if __name__ == "__main__":
    for nome, linhas in exportar(RAIZ / "dados" / "loja.db", RAIZ / "powerbi" / "dados").items():
        print(f"{nome}.csv: {linhas} linhas")
