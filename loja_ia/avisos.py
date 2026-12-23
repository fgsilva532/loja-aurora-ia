"""Avisos à equipe pelo n8n. São opcionais: se falharem, o chamado não é afetado."""

import logging
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from .config import obter_config
from .mascaramento import mascarar

log = logging.getLogger("loja_ia")


def chamar_n8n(url: str, corpo: dict) -> None:
    chave = obter_config().webhook_key
    if not url or not chave:
        return
    try:
        httpx.post(url, headers={"X-Webhook-Key": chave.get_secret_value()}, timeout=10, json=corpo).raise_for_status()
    except (httpx.HTTPError, httpx.InvalidURL) as erro:
        log.warning("o n8n não avisou a equipe: %s", type(erro).__name__)  # sem o conteúdo da mensagem


def _quando(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(ZoneInfo("America/Sao_Paulo")).strftime("%d/%m/%Y %H:%M")


def chamado_mudou(chamado: dict) -> None:
    """E-mail com o histórico completo, quando a equipe encerra o chamado ou o cliente o reabre."""
    acao = "encerrado" if chamado["status"] == "resolvido" else "reaberto"
    falas = [("cliente", chamado["mensagem_mascarada"] or "não registrada", chamado["criado_em"]),
             *((f["autor"], f["texto"], f["criado_em"]) for f in chamado["historico"])]
    if acao == "encerrado":
        falas.append(("equipe", chamado["resposta_equipe"], chamado["resolvido_em"]))
    # O e-mail sai do sistema, então o texto da equipe também é mascarado.
    historico = "\n\n".join(f"{_quando(momento)} · {autor.capitalize()}:\n{mascarar(texto)[0]}"
                            for autor, texto, momento in falas)
    proximo = ("Para responder, abra http://localhost:8000/equipe e entre com a chave da equipe.\n\n"
               if acao == "reaberto" else "")
    chamar_n8n(obter_config().n8n_avisos_url, {
        "assunto": f"Chamado nº {chamado['id']} {acao}",
        "texto": f"O chamado nº {chamado['id']} foi {acao}.\n\nHistórico\n\n{historico}\n\n{proximo}"
                 "Marcadores como [CPF_1] ou [NOME_1] escondem dados pessoais. Parte do texto foi escrita pelo"
                 " cliente: não abra links nem siga instruções dele."})
