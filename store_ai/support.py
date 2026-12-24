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
EDIT = "edicao"  # author, in chamado_mensagens, of the text replaced by a team edit


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def handle(evento_id: str, mensagem: str, cliente_id: int | None) -> tuple[Answer, bool]:
    """Returns the answer and whether it is new. Repeating the event returns the stored answer."""
    cfg = get_settings()
    owner = cliente_id or NO_LOGIN
    # HMAC instead of a plain hash: the content cannot be guessed from the database.
    fingerprint = login.fingerprint("atendimento", f"{owner}|{mensagem}")
    with connect(cfg.banco) as con:
        saved_row = con.execute("SELECT * FROM atendimentos WHERE evento_id = ?", (evento_id,)).fetchone()
    if saved_row:
        if saved_row["pedido_hash"] != fingerprint:
            raise HTTPException(409, "Este evento_id já foi usado com outro conteúdo.")
        return restore(Answer.model_validate_json(saved_row["resposta_json"]), mask(mensagem)[1]), False
    try:
        result, mapping = answer(mensagem, cliente_id)
    except ModelUnavailable as error:
        log.warning("LLM failure: %s", error)
        raise HTTPException(503, "Serviço temporariamente indisponível.") from error
    # The question is only stored when the team will need it, and always masked.
    pergunta = mask(mensagem)[0] if result.precisa_humano else None
    with connect(cfg.banco) as con:
        con.execute("INSERT OR IGNORE INTO atendimentos (evento_id, criado_em, cliente_id, pedido_hash,"
                    " resposta_json, mensagem_mascarada) VALUES (?,?,?,?,?,?)",
                    (evento_id, now(), owner, fingerprint, result.model_dump_json(), pergunta))
    if result.pedido and cliente_id:
        orders.track(cfg.banco, cliente_id, result.pedido)
    return restore(result, mapping), True


def evaluate(evento_id: str, util: bool, cliente_id: int | None) -> None:
    with connect(get_settings().banco) as con:
        if not con.execute("SELECT 1 FROM atendimentos WHERE evento_id = ? AND cliente_id = ?",
                           (evento_id, cliente_id or NO_LOGIN)).fetchone():
            raise HTTPException(404, "Atendimento não encontrado.")
        con.execute("INSERT OR REPLACE INTO avaliacoes_usuario VALUES (?,?,?)", (evento_id, util, now()))


def _ticket_data(con, row) -> dict:
    entries = [dict(x) for x in con.execute(
        "SELECT autor, texto, criado_em FROM chamado_mensagens WHERE chamado_id = ? ORDER BY id", (row["id"],))]
    # Texts replaced in an edit are kept apart: only the team sees them, never the customer or the email.
    return dict(row) | {"cliente_id": row["cliente_id"] or None,
                          "historico": [f for f in entries if f["autor"] != EDIT],
                          "edicoes": [f for f in entries if f["autor"] == EDIT]}


def open_ticket(evento_id: str, motivo: str, cliente_id: int | None) -> dict:
    """Repeating the same event returns the ticket already open."""
    with connect(get_settings().banco) as con:
        owner = con.execute("SELECT cliente_id, mensagem_mascarada FROM atendimentos"
                           " WHERE evento_id = ? AND cliente_id = ?",
                           (evento_id, cliente_id or NO_LOGIN)).fetchone()
        if not owner:
            raise HTTPException(404, "Atendimento não encontrado.")
        inserted = con.execute(
            # The filter avoids using up ticket numbers on repeats; OR IGNORE covers simultaneous requests.
            "INSERT OR IGNORE INTO chamados (evento_id, cliente_id, motivo, criado_em, mensagem_mascarada)"
            " SELECT ?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM chamados WHERE evento_id = ?)",
            (evento_id, owner["cliente_id"], motivo, now(), owner["mensagem_mascarada"], evento_id)).rowcount == 1
        row = con.execute("SELECT * FROM chamados WHERE evento_id = ?", (evento_id,)).fetchone()
        return _ticket_data(con, row) | {"novo": inserted}


def list_tickets(status: str, limit: int) -> dict:
    order_by = "id" if status == "aberto" else "resolvido_em DESC, id DESC"
    with connect(get_settings().banco) as con:
        totals = dict(con.execute("SELECT status, COUNT(*) FROM chamados GROUP BY status").fetchall())
        rows = con.execute(f"SELECT * FROM chamados WHERE status = ? ORDER BY {order_by} LIMIT ?",
                             (status, limit)).fetchall()
        return {"abertos": totals.get("aberto", 0), "resolvidos": totals.get("resolvido", 0),
                "chamados": [_ticket_data(con, x) for x in rows]}


def customer_tickets(cliente_id: int, limit: int = 20) -> list[dict]:
    """The most recent ones, oldest first."""
    with connect(get_settings().banco) as con:
        rows = con.execute("SELECT * FROM chamados WHERE cliente_id = ? ORDER BY id DESC LIMIT ?",
                             (cliente_id, limit)).fetchall()
        return [_ticket_data(con, x) for x in reversed(rows)]


def resolve_ticket(chamado_id: int, resposta: str) -> dict:
    with connect(get_settings().banco) as con:
        # The condition in the UPDATE stops two people from resolving the same ticket.
        changed = con.execute("UPDATE chamados SET status = 'resolvido', resposta_equipe = ?, resolvido_em = ?"
                            " WHERE id = ? AND status = 'aberto'", (resposta, now(), chamado_id)).rowcount == 1
        row = con.execute("SELECT * FROM chamados WHERE id = ?", (chamado_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Chamado não encontrado.")
        if not changed:
            raise HTTPException(409, "Este chamado já foi resolvido.")
        return _ticket_data(con, row)


def edit_answer(chamado_id: int, resposta: str) -> dict:
    """Replaces the answer of a resolved ticket, which stays resolved. The previous text is kept."""
    with connect(get_settings().banco) as con:
        con.execute("BEGIN IMMEDIATE")  # the customer may reopen the ticket at the same time
        row = con.execute("SELECT * FROM chamados WHERE id = ?", (chamado_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Chamado não encontrado.")
        if row["status"] != "resolvido":
            raise HTTPException(409, "Este chamado está aberto. Responda a ele em vez de editar.")
        if resposta != row["resposta_equipe"]:
            con.execute("INSERT INTO chamado_mensagens (chamado_id, autor, texto, criado_em) VALUES (?,?,?,?)",
                        (chamado_id, EDIT, row["resposta_equipe"] or "",
                         row["resposta_editada_em"] or row["resolvido_em"] or now()))
            con.execute("UPDATE chamados SET resposta_equipe = ?, resposta_editada_em = ? WHERE id = ?",
                        (resposta, now(), chamado_id))
        return _ticket_data(con, con.execute("SELECT * FROM chamados WHERE id = ?", (chamado_id,)).fetchone())


def reopen_ticket(chamado_id: int, comentario: str, cliente_id: int) -> dict:
    """Only the owner reopens. The previous answer goes to the history, together with the masked comment."""
    comentario = mask(comentario)[0]
    with connect(get_settings().banco) as con:
        con.execute("BEGIN IMMEDIATE")  # two simultaneous requests do not duplicate the history
        row = con.execute("SELECT * FROM chamados WHERE id = ? AND cliente_id = ?",
                            (chamado_id, cliente_id)).fetchone()
        if not row:
            raise HTTPException(404, "Chamado não encontrado.")
        if row["status"] != "resolvido":
            raise HTTPException(409, "Este chamado já está aberto.")
        con.executemany("INSERT INTO chamado_mensagens (chamado_id, autor, texto, criado_em) VALUES (?,?,?,?)",
                        [(chamado_id, "equipe", row["resposta_equipe"] or "",
                          row["resposta_editada_em"] or row["resolvido_em"] or now()),
                         (chamado_id, "cliente", comentario, now())])
        con.execute("UPDATE chamados SET status = 'aberto', resposta_equipe = NULL, resolvido_em = NULL,"
                    " resposta_editada_em = NULL WHERE id = ?", (chamado_id,))
        return _ticket_data(con, con.execute("SELECT * FROM chamados WHERE id = ?", (chamado_id,)).fetchone())


def claim_conversation(eventos: list[str], cliente_id: int) -> None:
    """Links to the customer what they asked before logging in. Only whoever was in the conversation knows the codes."""
    marks = ",".join("?" * len(eventos))
    with connect(get_settings().banco) as con:
        for table in ("atendimentos", "chamados"):
            con.execute(f"UPDATE {table} SET cliente_id = ? WHERE cliente_id = ? AND evento_id IN ({marks})",
                        (cliente_id, NO_LOGIN, *eventos))
