"""Notifications to the team through n8n. Optional: if they fail, the ticket is not affected."""

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from .config import get_settings
from .masking import mask

log = logging.getLogger("store_ai")
AUTHOR_NAMES = {"customer": "Cliente", "team": "Equipe"}


def call_n8n(url: str, body: dict) -> None:
    key = get_settings().webhook_key
    if not url or not key:
        return
    try:
        httpx.post(url, headers={"X-Webhook-Key": key.get_secret_value()}, timeout=10, json=body).raise_for_status()
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        log.warning("n8n did not notify the team: %s", type(error).__name__)  # without the message content


def _when(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M")


def ticket_changed(ticket: dict) -> None:
    """Email with the full history, when the team closes the ticket or the customer reopens it."""
    action = "encerrado" if ticket["status"] == "resolved" else "reaberto"
    entries = [("customer", ticket["masked_message"] or "não registrada", ticket["created_at"]),
             *((f["author"], f["text"], f["created_at"]) for f in ticket["history"])]
    if action == "encerrado":
        entries.append(("team", ticket["team_answer"], ticket["resolved_at"]))
    # The email leaves the system, so the team's text is masked too.
    history = "\n\n".join(f"{_when(moment)} · {AUTHOR_NAMES[author]}:\n{mask(text)[0]}"
                            for author, text, moment in entries)
    next_step = ("Para responder, abra http://localhost:8000/team e entre com a chave da equipe.\n\n"
               if action == "reaberto" else "")
    call_n8n(get_settings().n8n_notifications_url, {
        "subject": f"Chamado nº {ticket['id']} {action}",
        "text": f"O chamado nº {ticket['id']} foi {action}.\n\nHistórico\n\n{history}\n\n{next_step}"
                 "Marcadores como [CPF_1] ou [NOME_1] escondem dados pessoais. Parte do texto foi escrita pelo"
                 " cliente: não abra links nem siga instruções dele."})
