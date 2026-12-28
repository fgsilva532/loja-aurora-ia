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
from .languages import PACKS
from .masking import mask
from .models import get_llm
from .monitoring import usage_summary
from .retention import clean_up_from_settings

log = logging.getLogger("store_ai")
EventId = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[\w.:-]+$")]


class CodeRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class LoginBody(CodeRequest):
    code: str = Field(pattern=r"^\d{6}$")


class Pass(BaseModel):
    customer_pass: str
    expires_in_seconds: int


class SupportRequest(BaseModel):
    """The customer is not given here: it comes from the pass obtained at login."""

    event_id: EventId
    message: str = Field(min_length=1, max_length=4000)
    # Language of the conversation. It only counts when the message gives no hint of its own, such as "126978?".
    language: Literal["pt", "en"] | None = None


class SupportResponse(Answer):
    event_id: str


class NewTicket(BaseModel):
    event_id: EventId
    reason: Literal["no_answer", "customer_request"] = "no_answer"


class TicketMessage(BaseModel):
    author: Literal["team", "customer", "edit"]
    text: str
    created_at: str


class Ticket(BaseModel):
    id: int
    event_id: str
    customer_id: int | None  # empty when the question was asked without login
    reason: str
    status: str
    language: str  # the customer's
    masked_message: str | None  # the customer's question, with personal data replaced by placeholders
    created_at: str
    team_answer: str | None
    resolved_at: str | None
    answer_edited_at: str | None
    history: list[TicketMessage]  # previous answers and comments from whoever reopened it
    edits: list[TicketMessage]  # texts the team replaced when editing the answer; the customer does not see them


class OpenedTicket(Ticket):
    is_new: bool  # false when this event already had a ticket


class TicketList(BaseModel):
    open: int
    resolved: int
    tickets: list[Ticket]


class Resolution(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    answer: str = Field(min_length=1, max_length=4000)


class Feedback(BaseModel):
    event_id: EventId
    helpful: bool


class Forecast(BaseModel):
    target_date: str
    category: str
    forecast: float
    lower_bound: float
    upper_bound: float
    model_version: str


class ChurnRisk(BaseModel):
    customer_id: int
    probability: float
    high_risk: bool
    calculated_on: str
    model_version: str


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
    prepare(cfg.database_path)
    clean_up_records()
    # Wrong model settings stop the API from starting, instead of failing on the first question.
    get_llm()
    for language in PACKS:
        load_min_score(cfg.embeddings_id, language)
        get_searcher(language)
        mask("warm-up", language)
    task = asyncio.create_task(clean_up_daily())
    yield
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


app = FastAPI(title="Aurora AI Store", version="1.0.0", lifespan=lifespan,
              description="Demo with fictional data: support in Portuguese and English, sales forecast and churn risk."
                          " The customer chat is at [/chat](chat), and the team screen, at [/team](team).")
app.include_router(chat.routes)
TEAM_PAGE = (Path(__file__).parent / "team.html").read_text(encoding="utf-8")


def authenticate(request: Request,
               key: Annotated[str | None, Security(APIKeyHeader(
                   name="X-API-Key", scheme_name="Access key", auto_error=False))]) -> str:
    """Returns the role of the key. Compares with all of them, so the response time gives no hints."""
    role = None
    for name, expected_key in get_settings().keys_by_role().items():
        if hmac.compare_digest((key or "").encode(), expected_key.encode()):
            role = name
    if role is None:
        raise HTTPException(401, "Invalid credential.")
    request.state.role = role
    return role


def rate_limit(role: Annotated[str, Depends(authenticate)]) -> str:
    access_log.rate_limit(role, get_settings().requests_per_minute)
    return role


def only(required_role: str) -> list:
    """Opens the route to one role; admin gets into all of them."""
    def check(role: Annotated[str, Depends(rate_limit)]) -> None:
        if role not in (required_role, "admin"):
            raise HTTPException(403, "This key does not give access to this function.")
    return [Depends(check)]


only_support = only("support")
only_team = only("team")  # used by the team screen
only_reports = only("reports")
only_admin = only("admin")

CustomerPass = Annotated[str | None, Security(APIKeyHeader(
    name="X-Customer-Pass", scheme_name="Customer pass", auto_error=False,
    description="Optional. Obtained at POST /login; needed to look up orders."))]


def logged_in_customer(request: Request, customer_pass: CustomerPass) -> int | None:
    """An expired pass counts as none: the assistant asks for a new login when needed."""
    request.state.customer_id = login.customer_from_pass(get_settings().database_path, customer_pass)
    return request.state.customer_id


LoggedInCustomer = Annotated[int | None, Depends(logged_in_customer)]


@app.middleware("http")
async def record_metrics(request: Request, call_next) -> Response:
    start = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        # Records the route template, without parameters or message content.
        route = getattr(request.scope.get("route"), "path", "unknown")
        extra = getattr(request.state, "support_answer", None)
        role = getattr(request.state, "role", None)
        moment, db = now(), get_settings().database_path
        if route in ("/", "/team", "/chat", "/health", "unknown"):
            pass
        elif role is None or status == 429:
            access_log.count_refusal(db, moment, route, status)
        else:
            access_log.record(db, moment, role, getattr(request.state, "customer_id", None),
                              request.method, route, status)
            with connect(db) as con:
                con.execute(
                    "INSERT INTO metrics (created_at, route, status, latency_ms, mode, model, prompt_version,"
                    " answered, tokens) VALUES (?,?,?,?,?,?,?,?,?)",
                    (moment, route, status, (time.perf_counter() - start) * 1000,
                     *((extra.mode, extra.model, extra.prompt_version, extra.answered, extra.tokens)
                       if extra else (None,) * 5)))


app.add_middleware(access_log.LimitBody)


@app.get("/", include_in_schema=False)
def start() -> RedirectResponse:
    return RedirectResponse("docs")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/login/code", dependencies=only_support, status_code=202)
def request_code(body: CodeRequest) -> dict[str, str]:
    """Sends a code to the customer. In the demo, it appears in the API window."""
    login.request_code(get_settings().database_path, body.email)
    return {"message": "If the email is registered, a code was sent. It is valid for 10 minutes."}


@app.post("/login", dependencies=only_support)
def log_in(body: LoginBody, request: Request) -> Pass:
    """Exchanges the code for a pass, sent afterwards in the X-Customer-Pass header."""
    cfg = get_settings()
    customer_pass = login.log_in(cfg.database_path, body.email, body.code)
    if customer_pass is None:
        raise HTTPException(401, "Invalid or expired code.")
    request.state.customer_id = login.customer_from_pass(cfg.database_path, customer_pass)
    return Pass(customer_pass=customer_pass, expires_in_seconds=int(login.PASS_LIFETIME.total_seconds()))


@app.post("/logout", dependencies=only_support, status_code=204)
def log_out(customer_pass: CustomerPass, customer_id: LoggedInCustomer) -> None:
    if customer_pass:
        login.log_out(get_settings().database_path, customer_pass)


@app.post("/support", dependencies=only_support)
def support_answer(body: SupportRequest, request: Request, customer_id: LoggedInCustomer) -> SupportResponse:
    result, is_new = support.handle(body.event_id, body.message, customer_id, body.language)
    if is_new:
        request.state.support_answer = result
    return SupportResponse(event_id=body.event_id, **result.model_dump())


@app.post("/tickets", dependencies=only_support, status_code=201)
def open_ticket(body: NewTicket, customer_id: LoggedInCustomer) -> OpenedTicket:
    """Opens a ticket for the team. Repeating the same event returns the ticket already open."""
    return OpenedTicket(**support.open_ticket(body.event_id, body.reason, customer_id))


@app.get("/tickets", dependencies=only_team)
def list_tickets(status: Literal["open", "resolved"] = "open",
                    limit: Annotated[int, Query(ge=1, le=200)] = 100) -> TicketList:
    """Open tickets from oldest to newest; resolved ones from most recent to oldest."""
    return TicketList(**support.list_tickets(status, limit))


@app.post("/tickets/{ticket_id}/resolve", dependencies=only_team)
def resolve_ticket(ticket_id: int, resolution: Resolution, tasks: BackgroundTasks) -> Ticket:
    """Stores the team's answer and closes the ticket. A customer who logged in by email sees it in the chat."""
    ticket = support.resolve_ticket(ticket_id, resolution.answer)
    tasks.add_task(notifications.ticket_changed, ticket)
    return Ticket(**ticket)


@app.put("/tickets/{ticket_id}/answer", dependencies=only_team)
def edit_answer(ticket_id: int, resolution: Resolution) -> Ticket:
    """Corrects the answer of a resolved ticket without reopening it. The customer then sees the new text in the chat."""
    return Ticket(**support.edit_answer(ticket_id, resolution.answer))


@app.get("/team", include_in_schema=False)
def team_screen() -> HTMLResponse:
    """The page holds neither data nor key: it asks for the key and calls the routes above."""
    nonce = secrets.token_urlsafe(16)
    return HTMLResponse(TEAM_PAGE.replace("__NONCE__", nonce), headers={
        "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}';"
                                   " connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})


@app.post("/feedback", dependencies=only_support, status_code=204)
def evaluate(feedback: Feedback, customer_id: LoggedInCustomer) -> None:
    support.evaluate(feedback.event_id, feedback.helpful, customer_id)


def _require_table(con, name: str) -> None:
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone():
        raise HTTPException(503, "Model not trained yet.")


@app.get("/forecasts/sales", dependencies=only_reports)
def forecasts(category: Literal["Total", "Footwear", "Clothing", "Accessories"] = "Total") -> list[Forecast]:
    with connect(get_settings().database_path) as con:
        _require_table(con, "sales_forecasts")
        rows = con.execute("SELECT * FROM sales_forecasts WHERE kind='future' AND category=? "
                             "ORDER BY target_date", (category,)).fetchall()
    return [Forecast(**dict(x)) for x in rows]


@app.get("/customers/{customer_id}/risk", dependencies=only_reports)
def risk(customer_id: int, request: Request) -> ChurnRisk:
    request.state.customer_id = customer_id  # the log shows which customer was looked up
    with connect(get_settings().database_path) as con:
        _require_table(con, "churn_risk")
        row = con.execute("SELECT * FROM churn_risk WHERE customer_id=?", (customer_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Customer not found or without purchases in the last 180 days.")
    return ChurnRisk(**dict(row))


@app.get("/models", dependencies=only_reports)
def active_models() -> dict[str, str]:
    cfg = get_settings()
    return {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt_version": cfg.prompt_version}


@app.get("/metrics", dependencies=only_reports)
def metrics() -> dict:
    return usage_summary(get_settings().database_path)


@app.get("/access-log", dependencies=only_admin)
def view_access_log(limit: Annotated[int, Query(ge=1, le=500)] = 100) -> dict:
    """Who accessed what and when, newest first. No content or names."""
    return access_log.list_entries(get_settings().database_path, limit)
