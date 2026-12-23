"""Chat dos clientes. A página fala só com estas rotas e nunca recebe chave nem passe legível."""

import logging
import secrets
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from . import acessos, atendimentos, login
from .busca import obter_buscador
from .config import obter_config

log = logging.getLogger("loja_ia")
PAGINA = (Path(__file__).parent / "chat.html").read_text(encoding="utf-8")
COOKIE = "loja_passe"
ENCAMINHADA = "Não encontrei essa informação. Encaminhei a sua pergunta para a equipe."
# Código sorteado pela página: quem não fez a conversa não consegue adivinhá-lo.
Evento = Annotated[str, Field(pattern=r"^chat-[0-9a-f]{32}$")]


class Email(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class Entrada(Email):
    codigo: str = Field(pattern=r"^\d{6}$")
    eventos: list[Evento] = Field(default=[], max_length=50)


class Pergunta(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    evento_id: Evento
    mensagem: str = Field(min_length=1, max_length=2000)


class Resposta(BaseModel):
    resposta: str
    fontes: list[str]
    respondida: bool
    precisa_login: bool
    chamado: int | None


class Avaliacao(BaseModel):
    evento_id: Evento
    util: bool


class Reabertura(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    comentario: str = Field(min_length=1, max_length=2000)


class Fala(BaseModel):
    autor: str
    texto: str
    criado_em: str


class ChamadoCliente(BaseModel):
    """Só o que interessa ao cliente."""

    id: int
    status: str
    pergunta: str | None = Field(validation_alias="mensagem_mascarada")
    historico: list[Fala]
    resposta_equipe: str | None


class Estado(BaseModel):
    entrou: bool
    chamados: list[ChamadoCliente] = []


def proteger(request: Request, x_chat: Annotated[str | None, Header()] = None) -> None:
    """O cabeçalho próprio impede que outro site use o cookie do cliente. O limite é por visitante."""
    request.state.papel = "chat"
    if x_chat != "1":
        raise HTTPException(403, "Pedido recusado.")
    acessos.limitar(f"chat:{request.client.host if request.client else ''}", obter_config().limite_por_minuto)


Passe = Annotated[str | None, Cookie(alias=COOKIE)]


def visitante(request: Request, passe: Passe = None) -> int | None:
    request.state.cliente_id = login.cliente_do_passe(obter_config().banco, passe)
    return request.state.cliente_id


Visitante = Annotated[int | None, Depends(visitante)]


def cliente(quem: Visitante) -> int:
    if quem is None:
        raise HTTPException(401, "A sua entrada venceu. Entre de novo.")
    return quem


Cliente = Annotated[int, Depends(cliente)]
# Fora de /docs: aquela tela é para sistemas com chave, e estas rotas são só da página.
rotas = APIRouter(prefix="/chat", include_in_schema=False)
protegidas = APIRouter(dependencies=[Depends(proteger)])


@rotas.get("")
def pagina() -> HTMLResponse:
    nonce = secrets.token_urlsafe(16)
    return HTMLResponse(PAGINA.replace("__NONCE__", nonce), headers={
        "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}';"
                                   " connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})


def nomes_das_fontes(ids: list[str]) -> list[str]:
    titulos = {t.id: t.titulo for t in obter_buscador().trechos}
    return [f"Pedido {i.removeprefix('pedido#')}" if i.startswith("pedido#") else titulos.get(i, i) for i in ids]


def avisar_equipe(pergunta: Pergunta, passe: str | None) -> None:
    """O fluxo do n8n abre o chamado e envia o e-mail. Sem ele, o chamado é aberto do mesmo jeito, sem e-mail."""
    cfg = obter_config()
    if not cfg.n8n_webhook_url or not cfg.webhook_key:
        return
    try:
        httpx.post(cfg.n8n_webhook_url, headers={"X-Webhook-Key": cfg.webhook_key.get_secret_value()}, timeout=10,
                   json={"evento_id": pergunta.evento_id, "mensagem": pergunta.mensagem, "passe": passe or ""},
                   ).raise_for_status()
    except (httpx.HTTPError, httpx.InvalidURL) as erro:
        log.warning("o n8n não avisou a equipe: %s", type(erro).__name__)  # sem o conteúdo da mensagem


@protegidas.post("/mensagem")
def mensagem(pergunta: Pergunta, request: Request, quem: Visitante, passe: Passe = None) -> Resposta:
    resultado, novo = atendimentos.atender(pergunta.evento_id, pergunta.mensagem, quem)
    if novo:
        request.state.atendimento = resultado
    chamado = None
    if resultado.precisa_humano:
        if novo:
            avisar_equipe(pergunta, passe if quem else None)
        chamado = atendimentos.abrir_chamado(pergunta.evento_id, "sem_resposta", quem)["id"]
    return Resposta(resposta=ENCAMINHADA if chamado else resultado.resposta, fontes=nomes_das_fontes(resultado.fontes),
                    respondida=resultado.respondida, precisa_login=resultado.precisa_login, chamado=chamado)


@protegidas.post("/avaliacao", status_code=204)
def avaliacao(dados: Avaliacao, quem: Visitante) -> None:
    atendimentos.avaliar(dados.evento_id, dados.util, quem)


@protegidas.post("/codigo", status_code=202)
def codigo(dados: Email) -> None:
    login.pedir_codigo(obter_config().banco, dados.email)


@protegidas.post("/entrar", status_code=204)
def entrar(dados: Entrada, request: Request, response: Response) -> None:
    banco = obter_config().banco
    passe = login.entrar(banco, dados.email, dados.codigo)
    if passe is None:
        raise HTTPException(401, "Código inválido ou vencido.")
    request.state.cliente_id = login.cliente_do_passe(banco, passe)
    if dados.eventos:
        atendimentos.assumir_conversa(dados.eventos, request.state.cliente_id)
    # HttpOnly: nem um script na página consegue ler o passe.
    response.set_cookie(COOKIE, passe, max_age=int(login.VALIDADE_PASSE.total_seconds()), path="/chat",
                        httponly=True, samesite="strict", secure=request.url.scheme == "https")


@protegidas.post("/sair", status_code=204)
def sair(response: Response, quem: Visitante, passe: Passe = None) -> None:
    if passe:
        login.sair(obter_config().banco, passe)
    response.delete_cookie(COOKIE, path="/chat", httponly=True, samesite="strict")


@protegidas.get("/estado")
def estado(quem: Visitante) -> Estado:
    """A página consulta de tempos em tempos para mostrar as respostas da equipe."""
    if quem is None:
        return Estado(entrou=False)
    return Estado(entrou=True, chamados=atendimentos.chamados_do_cliente(quem))


@protegidas.post("/chamados/{chamado_id}/reabrir")
def reabrir(chamado_id: int, dados: Reabertura, quem: Cliente) -> ChamadoCliente:
    return ChamadoCliente.model_validate(atendimentos.reabrir_chamado(chamado_id, dados.comentario, quem))


rotas.include_router(protegidas)
