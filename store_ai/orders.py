"""Tracks the orders the customer asked about and prepares the notice when the status changes.

It only reads the order source (Odoo or database). What the assistant already said is kept in the API database.
"""

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .assistant import STATUS_NAMES, format_date, get_order
from .database import connect
from .odoo import OrdersUnavailable

log = logging.getLogger("store_ai")
MAX_ORDERS = 5  # orders checked per customer, starting with the most recently asked about
TIMEOUT = 3  # seconds; the team's answers arrive in the same poll and cannot wait long
NOTICE_LIFETIME = timedelta(days=7)  # after this, the change is no longer news to whoever logs in


def _now() -> str:
    # With milliseconds: the page tells two changes apart by their time.
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def track(db: Path, customer_id: int, order: dict) -> None:
    """Stores the status the customer has just received. The previous notice loses its meaning."""
    with connect(db) as con:
        con.execute("INSERT OR REPLACE INTO tracked_orders (customer_id, order_id, status, created_at)"
                    " VALUES (?,?,?,?)", (customer_id, order["order_id"], order["status"], _now()))


def _notice(order: dict) -> str:
    if order["status"] == "delivered":
        return (f"O pedido {order['order_id']} foi entregue."
                " Se você não o recebeu ou se ele veio com problema, fale com a nossa equipe.")
    return (f"O pedido {order['order_id']} agora está com status \"{STATUS_NAMES.get(order['status'], order['status'])}\"."
            f" Entrega prevista para {format_date(order['expected_delivery'])}.")


def changes(db: Path, customer_id: int) -> list[dict]:
    """Checks the tracked orders and returns the notices, oldest first."""
    with connect(db) as con:
        rows = con.execute("SELECT order_id, status FROM tracked_orders WHERE customer_id = ?"
                             " ORDER BY created_at DESC LIMIT ?", (customer_id, MAX_ORDERS)).fetchall()
    for row in rows:
        try:
            # The same lookup as the questions: it only returns the order if it still belongs to this customer.
            order = get_order(row["order_id"], customer_id, TIMEOUT)
        except OrdersUnavailable as error:
            log.warning("orders not checked: %s", error)
            break  # the page's next poll tries again
        if order and order["status"] and order["status"] != row["status"]:
            with connect(db) as con:
                # The condition stops two open tabs from recording the same change twice.
                con.execute("UPDATE tracked_orders SET status = ?, notice = ?, changed_at = ?"
                            " WHERE customer_id = ? AND order_id = ? AND status = ?",
                            (order["status"], _notice(order), _now(), customer_id, row["order_id"], row["status"]))
    limit = (datetime.now(UTC) - NOTICE_LIFETIME).isoformat(timespec="milliseconds")
    with connect(db) as con:
        return [dict(x) for x in con.execute(
            "SELECT order_id, notice, changed_at FROM tracked_orders"
            " WHERE customer_id = ? AND changed_at > ? ORDER BY changed_at", (customer_id, limit))]
