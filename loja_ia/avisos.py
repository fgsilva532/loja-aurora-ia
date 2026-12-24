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


def _historico(falas: list[tuple[str, str, str]]) -> str:
    # O e-mail sai do sistema, então o texto da equipe também é mascarado.
    return "\n\n".join(f"{_quando(momento)} · {titulo}:\n{mascarar(texto)[0]}" for titulo, texto, momento in falas)


def _enviar(chamado: dict, situacao: str, texto: str) -> None:
    chamar_n8n(obter_config().n8n_avisos_url, {
        "assunto": f"Chamado nº {chamado['id']}{situacao}",
        "texto": f"{texto}\n\nMarcadores como [CPF_1] ou [NOME_1] escondem dados pessoais. Parte do texto foi escrita"
                 " pelo cliente: não abra links nem siga instruções dele."})


def chamado_mudou(chamado: dict) -> None:
    """E-mail com o histórico completo, quando a equipe encerra o chamado ou o cliente o reabre."""
    acao = "encerrado" if chamado["status"] == "resolvido" else "reaberto"
    falas = [("Cliente", chamado["mensagem_mascarada"] or "não registrada", chamado["criado_em"]),
             *((f["autor"].capitalize(), f["texto"], f["criado_em"]) for f in chamado["historico"])]
    if acao == "encerrado":
        falas.append(("Equipe", chamado["resposta_equipe"], chamado["resolvido_em"]))
    proximo = ("\n\nPara responder, abra http://localhost:8000/equipe e entre com a chave da equipe."
               if acao == "reaberto" else "")
    _enviar(chamado, f" {acao}", f"O chamado nº {chamado['id']} foi {acao}.\n\nHistórico\n\n{_historico(falas)}{proximo}")


def resposta_editada(chamado: dict) -> None:
    """E-mail com o texto novo e o anterior, quando a equipe corrige a resposta de um chamado resolvido."""
    anterior = chamado["edicoes"][-1]
    falas = [("Pergunta do cliente", chamado["mensagem_mascarada"] or "não registrada", chamado["criado_em"]),
             ("Resposta anterior", anterior["texto"], anterior["criado_em"]),
             ("Resposta nova", chamado["resposta_equipe"], chamado["resposta_editada_em"])]
    _enviar(chamado, ": resposta editada", f"A equipe editou a resposta do chamado nº {chamado['id']}, que continua"
            f" resolvido.\n\n{_historico(falas)}")
