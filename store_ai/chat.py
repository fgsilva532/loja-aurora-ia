"""Customer chat. The page only talks to these routes and never receives a key or a readable pass."""

import secrets
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from . import access_log, support, notifications, login, orders
from .assistant import FORWARD_TO_TEAM
from .search import get_searcher
from .config import get_settings

PAGE = (Path(__file__).parent / "chat.html").read_text(encoding="utf-8")
COOKIE = "loja_passe"
FORWARDED = "Não encontrei essa informação. Encaminhei a sua pergunta para a equipe."
# Code drawn by the page: whoever was not in the conversation cannot guess it.
EventId = Annotated[str, Field(pattern=r"^chat-[0-9a-f]{32}$")]


class Email(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class LoginRequest(Email):
    codigo: str = Field(pattern=r"^\d{6}$")
    eventos: list[EventId] = Field(default=[], max_length=50)


class ChatQuestion(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    evento_id: EventId
    mensagem: str = Field(min_length=1, max_length=2000)


class ChatReply(BaseModel):
    resposta: str
    fontes: list[str]
    respondida: bool
    precisa_login: bool
    chamado: int | None


class Feedback(BaseModel):
    evento_id: EventId
    util: bool


class ReopenRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    comentario: str = Field(min_length=1, max_length=2000)


class HistoryEntry(BaseModel):
    autor: str
    texto: str
    criado_em: str


class CustomerTicket(BaseModel):
    """Only what matters to the customer."""

    id: int
    status: str
    pergunta: str | None = Field(validation_alias="mensagem_mascarada")
    historico: list[HistoryEntry]
    resposta_equipe: str | None
    resposta_editada_em: str | None


class OrderNotice(BaseModel):
    pedido_id: int
    aviso: str
    mudou_em: str


class ChatState(BaseModel):
    entrou: bool
    chamados: list[CustomerTicket] = []
    pedidos: list[OrderNotice] = []


def protect(request: Request, x_chat: Annotated[str | None, Header()] = None) -> None:
    """The custom header stops another site from using the customer's cookie. The limit is per visitor."""
    request.state.role = "chat"
    if x_chat != "1":
        raise HTTPException(403, "Pedido recusado.")
    access_log.rate_limit(f"chat:{request.client.host if request.client else ''}", get_settings().limite_por_minuto)


Pass = Annotated[str | None, Cookie(alias=COOKIE)]


def visitor(request: Request, passe: Pass = None) -> int | None:
    request.state.cliente_id = login.customer_from_pass(get_settings().banco, passe)
    return request.state.cliente_id


Visitor = Annotated[int | None, Depends(visitor)]


def customer(who: Visitor) -> int:
    if who is None:
        raise HTTPException(401, "A sua entrada venceu. Entre de novo.")
    return who


Customer = Annotated[int, Depends(customer)]
# Outside /docs: that screen is for systems with a key, and these routes belong to the page only.
routes = APIRouter(prefix="/chat", include_in_schema=False)
protected = APIRouter(dependencies=[Depends(protect)])


@routes.get("")
def page() -> HTMLResponse:
    nonce = secrets.token_urlsafe(16)
    return HTMLResponse(PAGE.replace("__NONCE__", nonce), headers={
        "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}';"
                                   " connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})


def source_names(ids: list[str]) -> list[str]:
    titles = {t.id: t.title for t in get_searcher().passages}
    return [f"Pedido {i.removeprefix('pedido#')}" if i.startswith("pedido#") else titles.get(i, i) for i in ids]


@protected.post("/mensagem")
def mensagem(pergunta: ChatQuestion, request: Request, who: Visitor, passe: Pass = None) -> ChatReply:
    result, novo = support.handle(pergunta.evento_id, pergunta.mensagem, who)
    if novo:
        request.state.support_answer = result
    chamado = None
    if result.precisa_humano:
        if novo:
            # The n8n workflow opens the ticket and sends the email. Without it, the ticket is opened just below, with no email.
            notifications.call_n8n(get_settings().n8n_webhook_url, {
                "evento_id": pergunta.evento_id, "mensagem": pergunta.mensagem, "passe": passe if who and passe else ""})
        chamado = support.open_ticket(pergunta.evento_id, "sem_resposta", who)["id"]
    texto = FORWARDED if result.resposta == FORWARD_TO_TEAM else result.resposta
    return ChatReply(resposta=texto, fontes=source_names(result.fontes),
                    respondida=result.respondida, precisa_login=result.precisa_login, chamado=chamado)


@protected.post("/avaliacao", status_code=204)
def feedback(dados: Feedback, who: Visitor) -> None:
    support.evaluate(dados.evento_id, dados.util, who)


@protected.post("/codigo", status_code=202)
def codigo(dados: Email) -> None:
    login.request_code(get_settings().banco, dados.email)


@protected.post("/entrar", status_code=204)
def log_in(dados: LoginRequest, request: Request, response: Response) -> None:
    banco = get_settings().banco
    passe = login.log_in(banco, dados.email, dados.codigo)
    if passe is None:
        raise HTTPException(401, "Código inválido ou vencido.")
    request.state.cliente_id = login.customer_from_pass(banco, passe)
    if dados.eventos:
        support.claim_conversation(dados.eventos, request.state.cliente_id)
    # HttpOnly: not even a script on the page can read the pass.
    response.set_cookie(COOKIE, passe, max_age=int(login.PASS_LIFETIME.total_seconds()), path="/chat",
                        httponly=True, samesite="strict", secure=request.url.scheme == "https")


@protected.post("/sair", status_code=204)
def log_out(response: Response, who: Visitor, passe: Pass = None) -> None:
    if passe:
        login.log_out(get_settings().banco, passe)
    response.delete_cookie(COOKIE, path="/chat", httponly=True, samesite="strict")


@protected.get("/estado")
def state(who: Visitor) -> ChatState:
    """The page polls this to show the team's answers and changes in the orders."""
    if who is None:
        return ChatState(entrou=False)
    return ChatState(entrou=True, chamados=support.customer_tickets(who),
                  pedidos=orders.changes(get_settings().banco, who))


@protected.post("/chamados/{chamado_id}/reabrir")
def reopen(chamado_id: int, dados: ReopenRequest, who: Customer, tasks: BackgroundTasks) -> CustomerTicket:
    chamado = support.reopen_ticket(chamado_id, dados.comentario, who)
    tasks.add_task(notifications.ticket_changed, chamado)  # after the response, so the customer does not wait
    return CustomerTicket.model_validate(chamado)


routes.include_router(protected)
