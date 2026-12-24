"""Support answers and tickets in the database. Used by the API and the customer chat."""

import logging
from datetime import UTC, datetime

from fastapi import HTTPException

from . import login, orders
from .assistant import Answer, answer, restore
from .database import NO_LOGIN, connect
from .config import get_settings
from .masking import mask
from .models import ModelUnavailable

log = logging.getLogger("store_ai")
EDIT = "edit"  # author, in ticket_messages, of the text replaced by a team edit


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def handle(event_id: str, message: str, customer_id: int | None) -> tuple[Answer, bool]:
    """Returns the answer and whether it is new. Repeating the event returns the stored answer."""
    cfg = get_settings()
    owner = customer_id or NO_LOGIN
    # HMAC instead of a plain hash: the content cannot be guessed from the database.
    fingerprint = login.fingerprint("support", f"{owner}|{message}")
    with connect(cfg.database_path) as con:
        saved_row = con.execute("SELECT * FROM support_requests WHERE event_id = ?", (event_id,)).fetchone()
    if saved_row:
        if saved_row["request_hash"] != fingerprint:
            raise HTTPException(409, "Este event_id já foi usado com outro conteúdo.")
        return restore(Answer.model_validate_json(saved_row["answer_json"]), mask(message)[1]), False
    try:
        result, mapping = answer(message, customer_id)
    except ModelUnavailable as error:
        log.warning("LLM failure: %s", error)
        raise HTTPException(503, "Serviço temporariamente indisponível.") from error
    # The question is only stored when the team will need it, and always masked.
    question = mask(message)[0] if result.needs_human else None
    with connect(cfg.database_path) as con:
        con.execute("INSERT OR IGNORE INTO support_requests (event_id, created_at, customer_id, request_hash,"
                    " answer_json, masked_message) VALUES (?,?,?,?,?,?)",
                    (event_id, now(), owner, fingerprint, result.model_dump_json(), question))
    if result.order and customer_id:
        orders.track(cfg.database_path, customer_id, result.order)
    return restore(result, mapping), True


def evaluate(event_id: str, helpful: bool, customer_id: int | None) -> None:
    with connect(get_settings().database_path) as con:
        if not con.execute("SELECT 1 FROM support_requests WHERE event_id = ? AND customer_id = ?",
                           (event_id, customer_id or NO_LOGIN)).fetchone():
            raise HTTPException(404, "Atendimento não encontrado.")
        con.execute("INSERT OR REPLACE INTO feedback VALUES (?,?,?)", (event_id, helpful, now()))


def _ticket_data(con, row) -> dict:
    entries = [dict(x) for x in con.execute(
        "SELECT author, text, created_at FROM ticket_messages WHERE ticket_id = ? ORDER BY id", (row["id"],))]
    # Texts replaced in an edit are kept apart: only the team sees them, never the customer or the email.
    return dict(row) | {"customer_id": row["customer_id"] or None,
                          "history": [f for f in entries if f["author"] != EDIT],
                          "edits": [f for f in entries if f["author"] == EDIT]}


def open_ticket(event_id: str, reason: str, customer_id: int | None) -> dict:
    """Repeating the same event returns the ticket already open."""
    with connect(get_settings().database_path) as con:
        owner = con.execute("SELECT customer_id, masked_message FROM support_requests"
                           " WHERE event_id = ? AND customer_id = ?",
                           (event_id, customer_id or NO_LOGIN)).fetchone()
        if not owner:
            raise HTTPException(404, "Atendimento não encontrado.")
        inserted = con.execute(
            # The filter avoids using up ticket numbers on repeats; OR IGNORE covers simultaneous requests.
            "INSERT OR IGNORE INTO tickets (event_id, customer_id, reason, created_at, masked_message)"
            " SELECT ?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM tickets WHERE event_id = ?)",
            (event_id, owner["customer_id"], reason, now(), owner["masked_message"], event_id)).rowcount == 1
        row = con.execute("SELECT * FROM tickets WHERE event_id = ?", (event_id,)).fetchone()
        return _ticket_data(con, row) | {"is_new": inserted}


def list_tickets(status: str, limit: int) -> dict:
    order_by = "id" if status == "open" else "resolved_at DESC, id DESC"
    with connect(get_settings().database_path) as con:
        totals = dict(con.execute("SELECT status, COUNT(*) FROM tickets GROUP BY status").fetchall())
        rows = con.execute(f"SELECT * FROM tickets WHERE status = ? ORDER BY {order_by} LIMIT ?",
                             (status, limit)).fetchall()
        return {"open": totals.get("open", 0), "resolved": totals.get("resolved", 0),
                "tickets": [_ticket_data(con, x) for x in rows]}


def customer_tickets(customer_id: int, limit: int = 20) -> list[dict]:
    """The most recent ones, oldest first."""
    with connect(get_settings().database_path) as con:
        rows = con.execute("SELECT * FROM tickets WHERE customer_id = ? ORDER BY id DESC LIMIT ?",
                             (customer_id, limit)).fetchall()
        return [_ticket_data(con, x) for x in reversed(rows)]


def resolve_ticket(ticket_id: int, answer: str) -> dict:
    with connect(get_settings().database_path) as con:
        # The condition in the UPDATE stops two people from resolving the same ticket.
        changed = con.execute("UPDATE tickets SET status = 'resolved', team_answer = ?, resolved_at = ?"
                            " WHERE id = ? AND status = 'open'", (answer, now(), ticket_id)).rowcount == 1
        row = con.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Chamado não encontrado.")
        if not changed:
            raise HTTPException(409, "Este chamado já foi resolvido.")
        return _ticket_data(con, row)


def edit_answer(ticket_id: int, answer: str) -> dict:
    """Replaces the answer of a resolved ticket, which stays resolved. The previous text is kept."""
    with connect(get_settings().database_path) as con:
        con.execute("BEGIN IMMEDIATE")  # the customer may reopen the ticket at the same time
        row = con.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Chamado não encontrado.")
        if row["status"] != "resolved":
            raise HTTPException(409, "Este chamado está aberto. Responda a ele em vez de editar.")
        if answer != row["team_answer"]:
            con.execute("INSERT INTO ticket_messages (ticket_id, author, text, created_at) VALUES (?,?,?,?)",
                        (ticket_id, EDIT, row["team_answer"] or "",
                         row["answer_edited_at"] or row["resolved_at"] or now()))
            con.execute("UPDATE tickets SET team_answer = ?, answer_edited_at = ? WHERE id = ?",
                        (answer, now(), ticket_id))
        return _ticket_data(con, con.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone())


def reopen_ticket(ticket_id: int, comment: str, customer_id: int) -> dict:
    """Only the owner reopens. The previous answer goes to the history, together with the masked comment."""
    comment = mask(comment)[0]
    with connect(get_settings().database_path) as con:
        con.execute("BEGIN IMMEDIATE")  # two simultaneous requests do not duplicate the history
        row = con.execute("SELECT * FROM tickets WHERE id = ? AND customer_id = ?",
                            (ticket_id, customer_id)).fetchone()
        if not row:
            raise HTTPException(404, "Chamado não encontrado.")
        if row["status"] != "resolved":
            raise HTTPException(409, "Este chamado já está aberto.")
        con.executemany("INSERT INTO ticket_messages (ticket_id, author, text, created_at) VALUES (?,?,?,?)",
                        [(ticket_id, "team", row["team_answer"] or "",
                          row["answer_edited_at"] or row["resolved_at"] or now()),
                         (ticket_id, "customer", comment, now())])
        con.execute("UPDATE tickets SET status = 'open', team_answer = NULL, resolved_at = NULL,"
                    " answer_edited_at = NULL WHERE id = ?", (ticket_id,))
        return _ticket_data(con, con.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone())


def claim_conversation(events: list[str], customer_id: int) -> None:
    """Links to the customer what they asked before logging in. Only whoever was in the conversation knows the codes."""
    marks = ",".join("?" * len(events))
    with connect(get_settings().database_path) as con:
        for table in ("support_requests", "tickets"):
            con.execute(f"UPDATE {table} SET customer_id = ? WHERE customer_id = ? AND event_id IN ({marks})",
                        (customer_id, NO_LOGIN, *events))
