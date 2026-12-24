"""Customer chat. The page only talks to these routes and never receives a key or a readable pass."""

import secrets
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from . import access_log, support, notifications, login, orders
from .search import get_searcher
from .config import get_settings
from .languages import PACKS

PAGE = (Path(__file__).parent / "chat.html").read_text(encoding="utf-8")
COOKIE = "store_pass"
# Code drawn by the page: whoever was not in the conversation cannot guess it.
EventId = Annotated[str, Field(pattern=r"^chat-[0-9a-f]{32}$")]


class Email(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class LoginRequest(Email):
    code: str = Field(pattern=r"^\d{6}$")
    events: list[EventId] = Field(default=[], max_length=50)


class ChatQuestion(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    event_id: EventId
    message: str = Field(min_length=1, max_length=2000)
    language: Literal["pt", "en"] | None = None  # of the conversation, for messages that give no hint of their own


class ChatReply(BaseModel):
    answer: str
    sources: list[str]
    answered: bool
    language: str
    needs_login: bool
    ticket: int | None


class Feedback(BaseModel):
    event_id: EventId
    helpful: bool


class ReopenRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    comment: str = Field(min_length=1, max_length=2000)


class HistoryEntry(BaseModel):
    author: str
    text: str
    created_at: str


class CustomerTicket(BaseModel):
    """Only what matters to the customer."""

    id: int
    status: str
    language: str
    question: str | None = Field(validation_alias="masked_message")
    history: list[HistoryEntry]
    team_answer: str | None
    answer_edited_at: str | None


class OrderNotice(BaseModel):
    order_id: int
    language: str
    notice: str
    changed_at: str


class ChatState(BaseModel):
    logged_in: bool
    tickets: list[CustomerTicket] = []
    orders: list[OrderNotice] = []


def protect(request: Request, x_chat: Annotated[str | None, Header()] = None) -> None:
    """The custom header stops another site from using the customer's cookie. The limit is per visitor."""
    request.state.role = "chat"
    if x_chat != "1":
        raise HTTPException(403, "Request refused.")
    access_log.rate_limit(f"chat:{request.client.host if request.client else ''}", get_settings().requests_per_minute)


Pass = Annotated[str | None, Cookie(alias=COOKIE)]


def visitor(request: Request, customer_pass: Pass = None) -> int | None:
    request.state.customer_id = login.customer_from_pass(get_settings().database_path, customer_pass)
    return request.state.customer_id


Visitor = Annotated[int | None, Depends(visitor)]


def customer(who: Visitor) -> int:
    if who is None:
        raise HTTPException(401, "Your login has expired. Log in again.")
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


def source_names(ids: list[str], language: str) -> list[str]:
    pack, titles = PACKS[language], {t.id: t.title for t in get_searcher(language).passages}
    return [f"{pack.ORDER_NAME} {i.removeprefix(pack.ORDER_ID)}" if i.startswith(pack.ORDER_ID) else titles.get(i, i) for i in ids]


@protected.post("/message")
def message(question: ChatQuestion, request: Request, who: Visitor, customer_pass: Pass = None) -> ChatReply:
    result, is_new = support.handle(question.event_id, question.message, who, question.language)
    if is_new:
        request.state.support_answer = result
    ticket = None
    if result.needs_human:
        if is_new:
            # The n8n workflow opens the ticket and sends the email. Without it, the ticket is opened just below, with no email.
            notifications.call_n8n(get_settings().n8n_webhook_url, {
                "event_id": question.event_id, "message": question.message, "language": result.language,
                "customer_pass": customer_pass if who and customer_pass else ""})
        ticket = support.open_ticket(question.event_id, "no_answer", who)["id"]
    pack = PACKS[result.language]
    text = pack.FORWARDED if result.answer == pack.FORWARD_TO_TEAM else result.answer
    return ChatReply(answer=text, sources=source_names(result.sources, result.language),
                     answered=result.answered, language=result.language, needs_login=result.needs_login, ticket=ticket)


@protected.post("/feedback", status_code=204)
def feedback(body: Feedback, who: Visitor) -> None:
    support.evaluate(body.event_id, body.helpful, who)


@protected.post("/code", status_code=202)
def code(body: Email) -> None:
    login.request_code(get_settings().database_path, body.email)


@protected.post("/login", status_code=204)
def log_in(body: LoginRequest, request: Request, response: Response) -> None:
    db = get_settings().database_path
    customer_pass = login.log_in(db, body.email, body.code)
    if customer_pass is None:
        raise HTTPException(401, "Invalid or expired code.")
    request.state.customer_id = login.customer_from_pass(db, customer_pass)
    if body.events:
        support.claim_conversation(body.events, request.state.customer_id)
    # HttpOnly: not even a script on the page can read the pass.
    response.set_cookie(COOKIE, customer_pass, max_age=int(login.PASS_LIFETIME.total_seconds()), path="/chat",
                        httponly=True, samesite="strict", secure=request.url.scheme == "https")


@protected.post("/logout", status_code=204)
def log_out(response: Response, who: Visitor, customer_pass: Pass = None) -> None:
    if customer_pass:
        login.log_out(get_settings().database_path, customer_pass)
    response.delete_cookie(COOKIE, path="/chat", httponly=True, samesite="strict")


@protected.get("/state")
def state(who: Visitor) -> ChatState:
    """The page polls this to show the team's answers and changes in the orders."""
    if who is None:
        return ChatState(logged_in=False)
    return ChatState(logged_in=True, tickets=support.customer_tickets(who),
                  orders=orders.changes(get_settings().database_path, who))


@protected.post("/tickets/{ticket_id}/reopen")
def reopen(ticket_id: int, body: ReopenRequest, who: Customer, tasks: BackgroundTasks) -> CustomerTicket:
    ticket = support.reopen_ticket(ticket_id, body.comment, who)
    tasks.add_task(notifications.ticket_changed, ticket)  # after the response, so the customer does not wait
    return CustomerTicket.model_validate(ticket)


routes.include_router(protected)
