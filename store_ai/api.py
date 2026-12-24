"""REST API of the demo. Run: uvicorn store_ai.api:app"""

import asyncio
import hmac
import logging
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, Response, Security
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, ConfigDict, Field

from . import access_log, support, notifications, chat, login
from .assistant import Answer
from .support import now
from .database import connect, prepare
from .search import load_min_score, get_searcher
from .config import get_settings
from .masking import mask
from .models import get_llm
from .monitoring import usage_summary
from .retention import clean_up_from_settings

log = logging.getLogger("store_ai")
EventId = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[\w.:-]+$")]


class CodeRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class LoginBody(CodeRequest):
    codigo: str = Field(pattern=r"^\d{6}$")


class Pass(BaseModel):
    passe: str
    validade_segundos: int


class SupportRequest(BaseModel):
    """The customer is not given here: it comes from the pass obtained at login."""

    evento_id: EventId
    mensagem: str = Field(min_length=1, max_length=4000)


class SupportResponse(Answer):
    evento_id: str


class NewTicket(BaseModel):
    evento_id: EventId
    motivo: Literal["sem_resposta", "pedido_do_cliente"] = "sem_resposta"


class TicketMessage(BaseModel):
    autor: Literal["equipe", "cliente", "edicao"]
    texto: str
    criado_em: str


class Ticket(BaseModel):
    id: int
    evento_id: str
    cliente_id: int | None  # empty when the question was asked without login
    motivo: str
    status: str
    mensagem_mascarada: str | None  # the customer's question, with personal data replaced by placeholders
    criado_em: str
    resposta_equipe: str | None
    resolvido_em: str | None
    resposta_editada_em: str | None
    historico: list[TicketMessage]  # previous answers and comments from whoever reopened it
    edicoes: list[TicketMessage]  # texts the team replaced when editing the answer; the customer does not see them


class OpenedTicket(Ticket):
    novo: bool  # false when this event already had a ticket


class TicketList(BaseModel):
    abertos: int
    resolvidos: int
    chamados: list[Ticket]


class Resolution(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    resposta: str = Field(min_length=1, max_length=4000)


class Feedback(BaseModel):
    evento_id: EventId
    util: bool


class Forecast(BaseModel):
    data_prevista: str
    categoria: str
    previsto: float
    limite_inferior: float
    limite_superior: float
    modelo_versao: str


class ChurnRisk(BaseModel):
    cliente_id: int
    probabilidade: float
    alto_risco: bool
    data_calculo: str
    modelo_versao: str


def clean_up_records() -> None:
    try:
        clean_up_from_settings()
    except Exception:  # a failed clean-up must not take support down
        log.exception("could not delete old records")


async def clean_up_daily() -> None:
    while True:
        await asyncio.sleep(24 * 60 * 60)
        await asyncio.to_thread(clean_up_records)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    cfg = get_settings()
    prepare(cfg.banco)
    clean_up_records()
    # Wrong model settings stop the API from starting, instead of failing on the first question.
    load_min_score(cfg.embeddings_id)
    get_llm()
    get_searcher()
    mask("aquecimento")
    task = asyncio.create_task(clean_up_daily())
    yield
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


app = FastAPI(title="Loja Aurora IA", version="1.0.0", lifespan=lifespan,
              description="Demonstração com dados fictícios: atendimento, previsão de vendas e risco de clientes."
                          " O chat dos clientes fica em [/chat](chat), e a tela da equipe, em [/equipe](equipe).")
app.include_router(chat.routes)
TEAM_PAGE = (Path(__file__).parent / "team.html").read_text(encoding="utf-8")


def authenticate(request: Request,
               key: Annotated[str | None, Security(APIKeyHeader(
                   name="X-API-Key", scheme_name="Chave de acesso", auto_error=False))]) -> str:
    """Returns the role of the key. Compares with all of them, so the response time gives no hints."""
    role = None
    for name, expected_key in get_settings().keys_by_role().items():
        if hmac.compare_digest((key or "").encode(), expected_key.encode()):
            role = name
    if role is None:
        raise HTTPException(401, "Credencial inválida.")
    request.state.role = role
    return role


def rate_limit(role: Annotated[str, Depends(authenticate)]) -> str:
    access_log.rate_limit(role, get_settings().limite_por_minuto)
    return role


def only(required_role: str) -> list:
    """Opens the route to one role; admin gets into all of them."""
    def check(role: Annotated[str, Depends(rate_limit)]) -> None:
        if role not in (required_role, "admin"):
            raise HTTPException(403, "Esta chave não dá acesso a esta função.")
    return [Depends(check)]


only_support = only("atendimento")
only_team = only("equipe")  # used by the team screen
only_reports = only("relatorios")
only_admin = only("admin")

CustomerPass = Annotated[str | None, Security(APIKeyHeader(
    name="X-Cliente-Passe", scheme_name="Passe do cliente", auto_error=False,
    description="Opcional. Obtido em POST /login; necessário para consultar pedidos."))]


def logged_in_customer(request: Request, passe: CustomerPass) -> int | None:
    """An expired pass counts as none: the assistant asks for a new login when needed."""
    request.state.cliente_id = login.customer_from_pass(get_settings().banco, passe)
    return request.state.cliente_id


LoggedInCustomer = Annotated[int | None, Depends(logged_in_customer)]


@app.middleware("http")
async def record_metrics(request: Request, call_next) -> Response:
    start = time.perf_counter()
    status = 500
    try:
        resposta = await call_next(request)
        status = resposta.status_code
        return resposta
    finally:
        # Records the route template, without parameters or message content.
        route = getattr(request.scope.get("route"), "path", "desconhecida")
        extra = getattr(request.state, "support_answer", None)
        role = getattr(request.state, "role", None)
        moment, banco = now(), get_settings().banco
        if route in ("/", "/equipe", "/chat", "/saude", "desconhecida"):
            pass
        elif role is None or status == 429:
            access_log.count_refusal(banco, moment, route, status)
        else:
            access_log.record(banco, moment, role, getattr(request.state, "cliente_id", None),
                              request.method, route, status)
            with connect(banco) as con:
                con.execute(
                    "INSERT INTO metricas (criado_em, rota, status, latencia_ms, modo, modelo, prompt_versao,"
                    " respondida, tokens) VALUES (?,?,?,?,?,?,?,?,?)",
                    (moment, route, status, (time.perf_counter() - start) * 1000,
                     *((extra.modo, extra.modelo, extra.prompt_versao, extra.respondida, extra.tokens)
                       if extra else (None,) * 5)))


app.add_middleware(access_log.LimitBody)


@app.get("/", include_in_schema=False)
def start() -> RedirectResponse:
    return RedirectResponse("docs")


@app.get("/saude")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/login/codigo", dependencies=only_support, status_code=202)
def request_code(pedido: CodeRequest) -> dict[str, str]:
    """Sends a code to the customer. In the demo, it appears in the API window."""
    login.request_code(get_settings().banco, pedido.email)
    return {"mensagem": "Se o e-mail estiver cadastrado, um código foi enviado. Ele vale por 10 minutos."}


@app.post("/login", dependencies=only_support)
def log_in(pedido: LoginBody, request: Request) -> Pass:
    """Exchanges the code for a pass, sent afterwards in the X-Cliente-Passe header."""
    cfg = get_settings()
    passe = login.log_in(cfg.banco, pedido.email, pedido.codigo)
    if passe is None:
        raise HTTPException(401, "Código inválido ou vencido.")
    request.state.cliente_id = login.customer_from_pass(cfg.banco, passe)
    return Pass(passe=passe, validade_segundos=int(login.PASS_LIFETIME.total_seconds()))


@app.post("/login/sair", dependencies=only_support, status_code=204)
def log_out(passe: CustomerPass, cliente_id: LoggedInCustomer) -> None:
    if passe:
        login.log_out(get_settings().banco, passe)


@app.post("/atendimento", dependencies=only_support)
def support_answer(pedido: SupportRequest, request: Request, cliente_id: LoggedInCustomer) -> SupportResponse:
    result, novo = support.handle(pedido.evento_id, pedido.mensagem, cliente_id)
    if novo:
        request.state.support_answer = result
    return SupportResponse(evento_id=pedido.evento_id, **result.model_dump())


@app.post("/chamados", dependencies=only_support, status_code=201)
def open_ticket(novo: NewTicket, cliente_id: LoggedInCustomer) -> OpenedTicket:
    """Opens a ticket for the team. Repeating the same event returns the ticket already open."""
    return OpenedTicket(**support.open_ticket(novo.evento_id, novo.motivo, cliente_id))


@app.get("/chamados", dependencies=only_team)
def list_tickets(status: Literal["aberto", "resolvido"] = "aberto",
                    limit: Annotated[int, Query(ge=1, le=200)] = 100) -> TicketList:
    """Open tickets from oldest to newest; resolved ones from most recent to oldest."""
    return TicketList(**support.list_tickets(status, limit))


@app.post("/chamados/{chamado_id}/resolver", dependencies=only_team)
def resolve_ticket(chamado_id: int, resolution: Resolution, tasks: BackgroundTasks) -> Ticket:
    """Stores the team's answer and closes the ticket. A customer who logged in by email sees it in the chat."""
    chamado = support.resolve_ticket(chamado_id, resolution.resposta)
    tasks.add_task(notifications.ticket_changed, chamado)
    return Ticket(**chamado)


@app.put("/chamados/{chamado_id}/resposta", dependencies=only_team)
def edit_answer(chamado_id: int, resolution: Resolution) -> Ticket:
    """Corrects the answer of a resolved ticket without reopening it. The customer then sees the new text in the chat."""
    return Ticket(**support.edit_answer(chamado_id, resolution.resposta))


@app.get("/equipe", include_in_schema=False)
def team_screen() -> HTMLResponse:
    """The page holds neither data nor key: it asks for the key and calls the routes above."""
    nonce = secrets.token_urlsafe(16)
    return HTMLResponse(TEAM_PAGE.replace("__NONCE__", nonce), headers={
        "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}';"
                                   " connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})


@app.post("/avaliacoes", dependencies=only_support, status_code=204)
def evaluate(feedback: Feedback, cliente_id: LoggedInCustomer) -> None:
    support.evaluate(feedback.evento_id, feedback.util, cliente_id)


def _require_table(con, name: str) -> None:
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone():
        raise HTTPException(503, "Modelo ainda não treinado.")


@app.get("/previsoes/vendas", dependencies=only_reports)
def forecasts(categoria: Literal["Total", "Calçados", "Roupas", "Acessórios"] = "Total") -> list[Forecast]:
    with connect(get_settings().banco) as con:
        _require_table(con, "previsoes_vendas")
        rows = con.execute("SELECT * FROM previsoes_vendas WHERE tipo='futuro' AND categoria=? "
                             "ORDER BY data_prevista", (categoria,)).fetchall()
    return [Forecast(**dict(x)) for x in rows]


@app.get("/clientes/{cliente_id}/risco", dependencies=only_reports)
def risk(cliente_id: int, request: Request) -> ChurnRisk:
    request.state.cliente_id = cliente_id  # the log shows which customer was looked up
    with connect(get_settings().banco) as con:
        _require_table(con, "risco_clientes")
        row = con.execute("SELECT * FROM risco_clientes WHERE cliente_id=?", (cliente_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Cliente sem compras nos últimos 180 dias ou inexistente.")
    return ChurnRisk(**dict(row))


@app.get("/modelos", dependencies=only_reports)
def active_models() -> dict[str, str]:
    cfg = get_settings()
    return {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt_versao": cfg.prompt_versao}


@app.get("/metricas", dependencies=only_reports)
def metrics() -> dict:
    return usage_summary(get_settings().banco)


@app.get("/acessos", dependencies=only_admin)
def view_access_log(limit: Annotated[int, Query(ge=1, le=500)] = 100) -> dict:
    """Who accessed what and when, newest first. No content or names."""
    return access_log.list_entries(get_settings().banco, limit)
