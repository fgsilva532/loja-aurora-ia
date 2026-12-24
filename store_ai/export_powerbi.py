"""Creates the Power BI tables, without name, document, email or phone.

Run: python -m store_ai.export_powerbi
"""

from pathlib import Path

import pandas as pd

from .database import connect
from .config import ROOT


def export(banco: Path, folder: Path) -> dict[str, int]:
    with connect(banco) as con:
        pedidos = pd.read_sql("SELECT pedido_id, cliente_id, data, categoria, valor, atraso_dias, status FROM pedidos", con)
        forecasts = pd.read_sql("SELECT * FROM previsoes_vendas", con)
        tables = {
            "d_cliente": pd.read_sql("SELECT cliente_id, pais, cadastro FROM clientes", con),
            "d_categoria": pd.DataFrame({"categoria": sorted(pedidos["categoria"].unique())}),
            "f_pedidos": pedidos,
            # The total has its own model and is kept apart so it is not added to the categories.
            "f_previsao_categoria": forecasts[forecasts["categoria"] != "Total"],
            "f_previsao_total": forecasts[forecasts["categoria"] == "Total"].drop(columns="categoria"),
            "f_risco_cliente": pd.read_sql("SELECT * FROM risco_clientes", con),
        }
    dias = pd.date_range(pedidos["data"].min(), forecasts["data_prevista"].max())
    tables["d_calendario"] = pd.DataFrame({
        "data": dias.strftime("%Y-%m-%d"), "ano": dias.year, "mes": dias.month,
        "ano_mes": dias.strftime("%Y-%m"), "dia_semana": dias.day_of_week + 1})
    folder.mkdir(parents=True, exist_ok=True)
    for name, table in tables.items():
        table.to_csv(folder / f"{name}.csv", index=False, encoding="utf-8")
    return {n: len(t) for n, t in tables.items()}


if __name__ == "__main__":
    for name, rows in export(ROOT / "dados" / "loja.db", ROOT / "powerbi" / "dados").items():
        print(f"{name}.csv: {rows} rows")
