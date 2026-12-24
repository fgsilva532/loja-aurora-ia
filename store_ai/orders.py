"""Tracks the orders the customer asked about and prepares the notice when the status changes.

It only reads the order source (Odoo or database). What the assistant already said is kept in the API database.
"""

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .assistant import get_order, format_date
from .database import connect
from .odoo import OrdersUnavailable

log = logging.getLogger("store_ai")
MAX_ORDERS = 5  # orders checked per customer, starting with the most recently asked about
TIMEOUT = 3  # seconds; the team's answers arrive in the same poll and cannot wait long
NOTICE_LIFETIME = timedelta(days=7)  # after this, the change is no longer news to whoever logs in


def _now() -> str:
    # With milliseconds: the page tells two changes apart by their time.
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def track(banco: Path, cliente_id: int, pedido: dict) -> None:
    """Stores the status the customer has just received. The previous notice loses its meaning."""
    with connect(banco) as con:
        con.execute("INSERT OR REPLACE INTO pedidos_acompanhados (cliente_id, pedido_id, status, criado_em)"
                    " VALUES (?,?,?,?)", (cliente_id, pedido["pedido_id"], pedido["status"], _now()))


def _notice(pedido: dict) -> str:
    if pedido["status"] == "entregue":
        return (f"O pedido {pedido['pedido_id']} foi entregue."
                " Se você não o recebeu ou se ele veio com problema, fale com a nossa equipe.")
    return (f"O pedido {pedido['pedido_id']} agora está com status \"{pedido['status']}\"."
            f" Entrega prevista para {format_date(pedido['entrega_prevista'])}.")


def changes(banco: Path, cliente_id: int) -> list[dict]:
    """Checks the tracked orders and returns the notices, oldest first."""
    with connect(banco) as con:
        rows = con.execute("SELECT pedido_id, status FROM pedidos_acompanhados WHERE cliente_id = ?"
                             " ORDER BY criado_em DESC LIMIT ?", (cliente_id, MAX_ORDERS)).fetchall()
    for row in rows:
        try:
            # The same lookup as the questions: it only returns the order if it still belongs to this customer.
            pedido = get_order(row["pedido_id"], cliente_id, TIMEOUT)
        except OrdersUnavailable as error:
            log.warning("orders not checked: %s", error)
            break  # the page's next poll tries again
        if pedido and pedido["status"] and pedido["status"] != row["status"]:
            with connect(banco) as con:
                # The condition stops two open tabs from recording the same change twice.
                con.execute("UPDATE pedidos_acompanhados SET status = ?, aviso = ?, mudou_em = ?"
                            " WHERE cliente_id = ? AND pedido_id = ? AND status = ?",
                            (pedido["status"], _notice(pedido), _now(), cliente_id, row["pedido_id"], row["status"]))
    limit = (datetime.now(UTC) - NOTICE_LIFETIME).isoformat(timespec="milliseconds")
    with connect(banco) as con:
        return [dict(x) for x in con.execute(
            "SELECT pedido_id, aviso, mudou_em FROM pedidos_acompanhados"
            " WHERE cliente_id = ? AND mudou_em > ? ORDER BY mudou_em", (cliente_id, limit))]
