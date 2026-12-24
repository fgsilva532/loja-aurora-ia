"""Customer chat: what the page can see, who sees the team's answer and who reopens a ticket."""

import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from store_ai import notifications, login
from store_ai.config import get_settings

NO_ANSWER = "Vocês vendem geladeira?"


def event(n):
    return f"chat-{n:032x}"


@pytest.fixture
def browser_client(customer):
    """A browser with no key at all, like the customer's."""
    def _open():
        return TestClient(customer.app, headers={"X-Chat": "1"})
    return _open


@pytest.fixture
def log_in_to_chat(monkeypatch):
    codes = {}
    monkeypatch.setattr(login, "send_code", codes.__setitem__)

    def _login(browser, customer_id, events=()):
        email = f"cliente{customer_id}@example.com"
        assert browser.post("/chat/code", json={"email": email}).status_code == 202
        r = browser.post("/chat/login", json={"email": email, "code": codes[customer_id], "events": list(events)})
        assert r.status_code == 204 and not r.content
        return r
    return _login


def ask_question(browser, message, n=1):
    return browser.post("/chat/message", json={"event_id": event(n), "message": message})


def resolve(customer, team, ticket, answer="Não vendemos."):
    r = customer.post(f"/tickets/{ticket}/resolve", json={"answer": answer}, headers=team)
    assert r.status_code == 200


def test_page_has_no_key(browser_client):
    r = browser_client().get("/chat")
    nonce = r.headers["content-security-policy"].split("nonce-")[1].split("'")[0]
    assert r.status_code == 200 and f'<script nonce="{nonce}">' in r.text and "__NONCE__" not in r.text
    assert not any(key in r.text for key in get_settings().keys_by_role().values())


def test_answers_with_source_name_and_takes_feedback(browser_client):
    browser = browser_client()
    r = ask_question(browser, "Quantos dias tenho para devolver um produto?").json()
    assert "30 dias" in r["answer"] and r["ticket"] is None
    assert r["sources"] == ["Trocas e devoluções: Prazo para devolver"]
    assert browser.post("/chat/feedback", json={"event_id": event(1), "helpful": True}).status_code == 204


def test_order_only_after_login(browser_client, log_in_to_chat, tables):
    order = tables[1].iloc[0]
    text, browser, another = f"Onde está o pedido {order['order_id']}?", browser_client(), browser_client()
    assert ask_question(browser, text).json()["needs_login"]
    log_in_to_chat(browser, int(order["customer_id"]))
    assert ask_question(browser, text, 2).json()["sources"] == [f"Pedido {order['order_id']}"]
    log_in_to_chat(another, int(order["customer_id"]) + 1)
    r = ask_question(another, text, 3).json()
    assert r["ticket"] and str(order["amount"]) not in r["answer"]


def test_notice_when_status_changes_in_the_database(browser_client, log_in_to_chat, tables):
    order = tables[1].iloc[0]  # delivered
    browser = browser_client()
    log_in_to_chat(browser, int(order["customer_id"]))
    ask_question(browser, f"Onde está o pedido {order['order_id']}?")
    assert browser.get("/chat/state").json()["orders"] == []
    with sqlite3.connect(get_settings().database_path) as con:
        con.execute("UPDATE orders SET status = 'in_transit' WHERE order_id = ?", (int(order["order_id"]),))
    [notice] = browser.get("/chat/state").json()["orders"]
    assert notice["order_id"] == order["order_id"] and "em transporte" in notice["notice"]


def test_pass_stays_in_a_cookie_the_page_cannot_read(browser_client, log_in_to_chat):
    browser = browser_client()
    cookie = log_in_to_chat(browser, 1).headers["set-cookie"]
    assert "HttpOnly" in cookie and "samesite=strict" in cookie.lower() and "Path=/chat" in cookie
    assert browser.get("/chat/state").json()["logged_in"]
    assert browser.post("/chat/logout").status_code == 204
    assert not browser.get("/chat/state").json()["logged_in"]


@pytest.mark.parametrize(("method", "route"), [
    ("GET", "state"), ("POST", "message"), ("POST", "feedback"), ("POST", "code"), ("POST", "login"),
    ("POST", "logout"), ("POST", "tickets/1/reopen")])
def test_another_site_cannot_use_the_chat(customer, method, route):
    assert TestClient(customer.app).request(method, f"/chat/{route}", json={}).status_code == 403


def test_team_answer_reaches_the_owner(customer, browser_client, log_in_to_chat, team):
    owner, another, visitor = browser_client(), browser_client(), browser_client()
    log_in_to_chat(owner, 1), log_in_to_chat(another, 2)
    number = ask_question(owner, NO_ANSWER).json()["ticket"]
    assert owner.get("/chat/state").json()["tickets"][0]["status"] == "open"
    resolve(customer, team, number)
    ticket = owner.get("/chat/state").json()["tickets"][0]
    assert ticket == {"id": number, "status": "resolved", "language": "pt", "question": NO_ANSWER, "history": [],
                       "team_answer": "Não vendemos.", "answer_edited_at": None}
    assert another.get("/chat/state").json() == {"logged_in": True, "tickets": [], "orders": []}
    assert visitor.get("/chat/state").json() == {"logged_in": False, "tickets": [], "orders": []}


def test_logging_in_later_links_the_ticket_to_the_customer(customer, browser_client, log_in_to_chat, team):
    browser, another = browser_client(), browser_client()
    number = ask_question(browser, NO_ANSWER).json()["ticket"]
    log_in_to_chat(browser, 1, [event(1)])
    assert [c["id"] for c in browser.get("/chat/state").json()["tickets"]] == [number]
    # A ticket that already has an owner does not change hands, not even with the conversation code.
    log_in_to_chat(another, 2, [event(1)])
    assert another.get("/chat/state").json()["tickets"] == []


def test_reopening_keeps_the_history(customer, browser_client, log_in_to_chat, team):
    browser = browser_client()
    log_in_to_chat(browser, 1)
    number = ask_question(browser, NO_ANSWER).json()["ticket"]
    route = f"/chat/tickets/{number}/reopen"
    comment = {"comment": "E fogão? Meu CPF é 529.982.247-25."}
    assert browser.post(route, json=comment).status_code == 409  # still open
    resolve(customer, team, number)
    assert browser.post(route, json={"comment": "  "}).status_code == 422
    assert browser.post(route, json=comment).json()["status"] == "open"
    assert browser.post(route, json=comment).status_code == 409

    team_view = customer.get("/tickets", headers=team).json()["tickets"][0]
    assert team_view["team_answer"] is None and team_view["resolved_at"] is None
    assert [(f["author"], f["text"]) for f in team_view["history"]] == [
        ("team", "Não vendemos."), ("customer", "E fogão? Meu CPF é [CPF_1].")]
    resolve(customer, team, number, "Também não.")
    final = browser.get("/chat/state").json()["tickets"][0]
    assert final["team_answer"] == "Também não." and len(final["history"]) == 2


def edit(customer, ticket, answer, headers):
    return customer.put(f"/tickets/{ticket}/answer", json={"answer": answer}, headers=headers)


def test_team_edits_the_answer(customer, browser_client, log_in_to_chat, team, monkeypatch):
    browser = browser_client()
    log_in_to_chat(browser, 1)
    number = ask_question(browser, NO_ANSWER).json()["ticket"]
    assert edit(customer, number, "x", team).status_code == 409  # still open
    resolve(customer, team, number, "Não vendmos.")
    assert edit(customer, number, "  ", team).status_code == 422
    assert edit(customer, 999, "x", team).status_code == 404
    assert edit(customer, number, "x", {}).status_code == 403  # the support key cannot edit
    same = edit(customer, number, "Não vendmos.", team).json()
    assert same["edits"] == [] and same["answer_edited_at"] is None

    edited = edit(customer, number, " Não vendemos. ", team).json()
    assert edited["status"] == "resolved" and edited["team_answer"] == "Não vendemos."
    assert edited["answer_edited_at"] and [f["text"] for f in edited["edits"]] == ["Não vendmos."]
    state = browser.get("/chat/state")
    shown = state.json()["tickets"][0]
    assert shown["team_answer"] == "Não vendemos." and shown["answer_edited_at"] and shown["history"] == []
    assert "vendmos" not in state.text  # the replaced text is for the team only

    sent = []
    monkeypatch.setattr(notifications, "call_n8n", lambda url, body: sent.append(body["text"]))
    reopened = browser.post(f"/chat/tickets/{number}/reopen", json={"comment": "E fogão?"})
    assert [f["text"] for f in reopened.json()["history"]] == ["Não vendemos.", "E fogão?"]
    assert "vendmos" not in reopened.text + sent[0]
    resolve(customer, team, number, "Também não.")
    final = customer.get("/tickets?status=resolved", headers=team).json()["tickets"][0]
    assert final["answer_edited_at"] is None and len(final["edits"]) == 1


def test_only_the_owner_reopens(customer, browser_client, log_in_to_chat, team):
    owner, another, visitor = browser_client(), browser_client(), browser_client()
    log_in_to_chat(owner, 1), log_in_to_chat(another, 2)
    number = ask_question(owner, NO_ANSWER).json()["ticket"]
    anonymous = ask_question(visitor, NO_ANSWER, 2).json()["ticket"]
    resolve(customer, team, number), resolve(customer, team, anonymous)
    body = {"comment": "x"}
    assert another.post(f"/chat/tickets/{number}/reopen", json=body).status_code == 404
    assert another.post(f"/chat/tickets/{anonymous}/reopen", json=body).status_code == 404
    assert visitor.post(f"/chat/tickets/{anonymous}/reopen", json=body).status_code == 401


@pytest.mark.parametrize("live", [True, False])
def test_notification_through_n8n(browser_client, monkeypatch, live):
    sent = []

    def post(url, headers, timeout, json):
        sent.append((headers, json))
        if not live:
            raise httpx.ConnectError("desligado")
        return httpx.Response(200, request=httpx.Request("POST", url))
    monkeypatch.setattr(notifications.httpx, "post", post)
    monkeypatch.setattr(get_settings(), "n8n_webhook_url", "http://n8n.example/webhook")
    monkeypatch.setattr(get_settings(), "webhook_key", SecretStr("segredo-do-webhook"))
    browser = browser_client()
    ask_question(browser, "Vocês aceitam Pix?")
    assert not sent  # only what needs a person
    r = ask_question(browser, NO_ANSWER, 2)
    assert r.json()["ticket"] and "segredo" not in r.text
    assert ask_question(browser, NO_ANSWER, 2).json()["ticket"] == r.json()["ticket"]
    assert sent == [({"X-Webhook-Key": "segredo-do-webhook"},
                         {"event_id": event(2), "message": NO_ANSWER, "language": "pt", "customer_pass": ""})]


def test_email_on_close_and_reopen(customer, browser_client, log_in_to_chat, team, monkeypatch):
    sent = []
    monkeypatch.setattr(notifications, "call_n8n", lambda url, body: sent.append((url, body)))
    monkeypatch.setattr(get_settings(), "n8n_notifications_url", "http://n8n.example/ticket")
    browser = browser_client()
    log_in_to_chat(browser, 1)
    number = ask_question(browser, NO_ANSWER).json()["ticket"]
    sent.clear()
    resolve(customer, team, number, "Não vendemos. CPF 529.982.247-25 conferido.")
    route = f"/chat/tickets/{number}/reopen"
    assert browser.post(route, json={"comment": "E fogão?"}).status_code == 200
    assert browser.post(route, json={"comment": "E fogão?"}).status_code == 409  # a refused one sends no email
    assert [c["subject"] for _, c in sent] == [f"Ticket #{number} closed", f"Ticket #{number} reopened"]
    assert {url for url, _ in sent} == {"http://n8n.example/ticket"}
    closed, reopened = (c["text"] for _, c in sent)
    assert NO_ANSWER in closed and "Não vendemos." in closed and "/team" not in closed
    assert reopened.index(NO_ANSWER) < reopened.index("Não vendemos.") < reopened.index("E fogão?")
    assert "529.982" not in closed + reopened


def test_limit_per_visitor(browser_client, monkeypatch):
    monkeypatch.setattr(get_settings(), "requests_per_minute", 2)
    assert [browser_client().get("/chat/state").status_code for _ in range(3)] == [200, 200, 429]


def test_history_is_deleted_with_the_ticket(browser_client, log_in_to_chat, customer, team):
    from store_ai.retention import clean_up
    browser, db = browser_client(), get_settings().database_path
    log_in_to_chat(browser, 1)
    number = ask_question(browser, NO_ANSWER).json()["ticket"]
    resolve(customer, team, number)
    browser.post(f"/chat/tickets/{number}/reopen", json={"comment": "x"})
    clean_up(db, 90, 365, delete=True)
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT count(*) FROM ticket_messages").fetchone() == (2,)
        con.execute("UPDATE tickets SET status = 'resolved', resolved_at = '2020-01-01'")
    clean_up(db, 90, 365, delete=True)
    with sqlite3.connect(db) as con:
        assert con.execute("SELECT count(*) FROM ticket_messages").fetchone() == (0,)
