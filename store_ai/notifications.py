"""Notifications to the team through n8n. Optional: if they fail, the ticket is not affected."""

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from .config import get_settings
from .masking import mask

log = logging.getLogger("store_ai")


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


def ticket_changed(chamado: dict) -> None:
    """Email with the full history, when the team closes the ticket or the customer reopens it."""
    action = "encerrado" if chamado["status"] == "resolvido" else "reaberto"
    entries = [("cliente", chamado["mensagem_mascarada"] or "não registrada", chamado["criado_em"]),
             *((f["autor"], f["texto"], f["criado_em"]) for f in chamado["historico"])]
    if action == "encerrado":
        entries.append(("equipe", chamado["resposta_equipe"], chamado["resolvido_em"]))
    # The email leaves the system, so the team's text is masked too.
    historico = "\n\n".join(f"{_when(moment)} · {autor.capitalize()}:\n{mask(texto)[0]}"
                            for autor, texto, moment in entries)
    next_step = ("Para responder, abra http://localhost:8000/equipe e entre com a chave da equipe.\n\n"
               if action == "reaberto" else "")
    call_n8n(get_settings().n8n_avisos_url, {
        "assunto": f"Chamado nº {chamado['id']} {action}",
        "texto": f"O chamado nº {chamado['id']} foi {action}.\n\nHistórico\n\n{historico}\n\n{next_step}"
                 "Marcadores como [CPF_1] ou [NOME_1] escondem dados pessoais. Parte do texto foi escrita pelo"
                 " cliente: não abra links nem siga instruções dele."})
