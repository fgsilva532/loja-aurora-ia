"""Read-only order lookup in Odoo, through the JSON-2 API. Used with ORDERS_SOURCE=odoo.

Also supports odoo/instalar.sh:
    python -m store_ai.odoo export <folder>    writes customers and orders to CSV
    python -m store_ai.odoo store-key          reads the key from standard input and stores it in .env
"""

import csv
import sys
from pathlib import Path

import httpx

from .database import connect
from .keys import store
from .config import get_settings

FIELDS = ["number", "customer", "date", "category", "amount", "status", "expected_delivery"]


class OrdersUnavailable(RuntimeError):
    """Odoo did not respond or refused the query."""


def get_order(order_id: int, customer_id: int, timeout_s: float = 10) -> dict | None:
    """Only returns the order if it belongs to the customer: both numbers go in the filter."""
    cfg = get_settings()
    try:
        response = httpx.post(f"{cfg.odoo_url.rstrip('/')}/json/2/store.order/search_read", timeout=timeout_s,
                              headers={"Authorization": f"bearer {cfg.odoo_api_key.get_secret_value()}"},
                              json={"domain": [["number", "=", str(order_id)], ["customer", "=", str(customer_id)]],
                                    "fields": FIELDS, "limit": 1})
        response.raise_for_status()
        rows = response.json()
        if not rows:
            return None
        p = rows[0]
        # Extra check: an ignored filter must not show another person's order.
        if (p["number"], p["customer"]) != (str(order_id), str(customer_id)):
            raise ValueError("Odoo returned another order")
        return {"order_id": order_id} | {c: p[c] for c in FIELDS[2:]}
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError) as error:
        # Only the error type: the message could carry order data into the log.
        code = f" {error.response.status_code}" if isinstance(error, httpx.HTTPStatusError) else ""
        raise OrdersUnavailable(f"{type(error).__name__}{code}") from error


def export(folder: Path) -> None:
    queries = {"customers": "SELECT customer_id, name, country, email FROM customers",
                 "orders": "SELECT order_id, customer_id, date, category, amount, status, expected_delivery FROM orders"}
    with connect(get_settings().database_path) as con:
        for name, query in queries.items():
            cursor = con.execute(query)
            with open(folder / f"{name}.csv", "w", encoding="utf-8", newline="") as file:
                writer = csv.writer(file)
                writer.writerow(c[0] for c in cursor.description)
                writer.writerows(cursor)


def main() -> None:
    if sys.argv[1] == "export":
        export(Path(sys.argv[2]))
    elif sys.argv[1] == "store-key":
        store("ODOO_API_KEY", sys.stdin.read().strip())
        print("Odoo key stored in .env.")


if __name__ == "__main__":
    main()
