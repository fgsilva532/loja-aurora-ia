"""Read-only order lookup in Odoo, through the JSON-2 API. Used with PEDIDOS_ORIGEM=odoo.

Also supports odoo/instalar.sh:
    python -m store_ai.odoo exportar <folder>    writes customers and orders to CSV
    python -m store_ai.odoo guardar-chave        reads the key from standard input and stores it in .env
"""

import csv
import sys
from pathlib import Path

import httpx

from .database import connect
from .keys import store
from .config import get_settings

FIELDS = ["numero", "cliente", "data", "categoria", "valor", "status", "entrega_prevista"]


class OrdersUnavailable(RuntimeError):
    """Odoo did not respond or refused the query."""


def get_order(pedido_id: int, cliente_id: int, timeout_s: float = 10) -> dict | None:
    """Only returns the order if it belongs to the customer: both numbers go in the filter."""
    cfg = get_settings()
    try:
        resposta = httpx.post(f"{cfg.odoo_url.rstrip('/')}/json/2/loja.pedido/search_read", timeout=timeout_s,
                              headers={"Authorization": f"bearer {cfg.odoo_api_key.get_secret_value()}"},
                              json={"domain": [["numero", "=", str(pedido_id)], ["cliente", "=", str(cliente_id)]],
                                    "fields": FIELDS, "limit": 1})
        resposta.raise_for_status()
        rows = resposta.json()
        if not rows:
            return None
        p = rows[0]
        # Extra check: an ignored filter must not show another person's order.
        if (p["numero"], p["cliente"]) != (str(pedido_id), str(cliente_id)):
            raise ValueError("Odoo returned another order")
        return {"pedido_id": pedido_id} | {c: p[c] for c in FIELDS[2:]}
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError) as error:
        # Only the error type: the message could carry order data into the log.
        codigo = f" {error.response.status_code}" if isinstance(error, httpx.HTTPStatusError) else ""
        raise OrdersUnavailable(f"{type(error).__name__}{codigo}") from error


def export(folder: Path) -> None:
    queries = {"clientes": "SELECT cliente_id, nome, pais, email FROM clientes",
                 "pedidos": "SELECT pedido_id, cliente_id, data, categoria, valor, status, entrega_prevista FROM pedidos"}
    with connect(get_settings().banco) as con:
        for name, query in queries.items():
            cursor = con.execute(query)
            with open(folder / f"{name}.csv", "w", encoding="utf-8", newline="") as file:
                writer = csv.writer(file)
                writer.writerow(c[0] for c in cursor.description)
                writer.writerows(cursor)


def main() -> None:
    if sys.argv[1] == "exportar":
        export(Path(sys.argv[2]))
    elif sys.argv[1] == "guardar-chave":
        store("ODOO_API_KEY", sys.stdin.read().strip())
        print("Odoo key stored in .env.")


if __name__ == "__main__":
    main()
