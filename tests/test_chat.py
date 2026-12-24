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

    def _login(browser, cliente_id, eventos=()):
        email = f"cliente{cliente_id}@example.com"
        assert browser.post("/chat/codigo", json={"email": email}).status_code == 202
        r = browser.post("/chat/entrar", json={"email": email, "codigo": codes[cliente_id], "eventos": list(eventos)})
        assert r.status_code == 204 and not r.content
        return r
    return _login


def ask_question(browser, mensagem, n=1):
    return browser.post("/chat/mensagem", json={"evento_id": event(n), "mensagem": mensagem})


def resolve(customer, team, chamado, resposta="Não vendemos."):
    r = customer.post(f"/chamados/{chamado}/resolver", json={"resposta": resposta}, headers=team)
    assert r.status_code == 200


def test_page_has_no_key(browser_client):
    r = browser_client().get("/chat")
    nonce = r.headers["content-security-policy"].split("nonce-")[1].split("'")[0]
    assert r.status_code == 200 and f'<script nonce="{nonce}">' in r.text and "__NONCE__" not in r.text
    assert not any(key in r.text for key in get_settings().keys_by_role().values())


def test_answers_with_source_name_and_takes_feedback(browser_client):
    browser = browser_client()
    r = ask_question(browser, "Quantos dias tenho para devolver um produto?").json()
    assert "30 dias" in r["resposta"] and r["chamado"] is None
    assert r["fontes"] == ["Trocas e devoluções: Prazo para devolver"]
    assert browser.post("/chat/avaliacao", json={"evento_id": event(1), "util": True}).status_code == 204


def test_order_only_after_login(browser_client, log_in_to_chat, tables):
    pedido = tables[1].iloc[0]
    texto, browser, another = f"Onde está o pedido {pedido['pedido_id']}?", browser_client(), browser_client()
    assert ask_question(browser, texto).json()["precisa_login"]
    log_in_to_chat(browser, int(pedido["cliente_id"]))
    assert ask_question(browser, texto, 2).json()["fontes"] == [f"Pedido {pedido['pedido_id']}"]
    log_in_to_chat(another, int(pedido["cliente_id"]) + 1)
    r = ask_question(another, texto, 3).json()
    assert r["chamado"] and str(pedido["valor"]) not in r["resposta"]


def test_notice_when_status_changes_in_the_database(browser_client, log_in_to_chat, tables):
    pedido = tables[1].iloc[0]  # delivered
    browser = browser_client()
    log_in_to_chat(browser, int(pedido["cliente_id"]))
    ask_question(browser, f"Onde está o pedido {pedido['pedido_id']}?")
    assert browser.get("/chat/estado").json()["pedidos"] == []
    with sqlite3.connect(get_settings().banco) as con:
        con.execute("UPDATE pedidos SET status = 'em transporte' WHERE pedido_id = ?", (int(pedido["pedido_id"]),))
    [aviso] = browser.get("/chat/estado").json()["pedidos"]
    assert aviso["pedido_id"] == pedido["pedido_id"] and "em transporte" in aviso["aviso"]


def test_pass_stays_in_a_cookie_the_page_cannot_read(browser_client, log_in_to_chat):
    browser = browser_client()
    cookie = log_in_to_chat(browser, 1).headers["set-cookie"]
    assert "HttpOnly" in cookie and "samesite=strict" in cookie.lower() and "Path=/chat" in cookie
    assert browser.get("/chat/estado").json()["entrou"]
    assert browser.post("/chat/sair").status_code == 204
    assert not browser.get("/chat/estado").json()["entrou"]


@pytest.mark.parametrize(("method", "route"), [
    ("GET", "estado"), ("POST", "mensagem"), ("POST", "avaliacao"), ("POST", "codigo"), ("POST", "entrar"),
    ("POST", "sair"), ("POST", "chamados/1/reabrir")])
def test_another_site_cannot_use_the_chat(customer, method, route):
    assert TestClient(customer.app).request(method, f"/chat/{route}", json={}).status_code == 403


def test_team_answer_reaches_the_owner(customer, browser_client, log_in_to_chat, team):
    owner, another, visitor = browser_client(), browser_client(), browser_client()
    log_in_to_chat(owner, 1), log_in_to_chat(another, 2)
    number = ask_question(owner, NO_ANSWER).json()["chamado"]
    assert owner.get("/chat/estado").json()["chamados"][0]["status"] == "aberto"
    resolve(customer, team, number)
    chamado = owner.get("/chat/estado").json()["chamados"][0]
    assert chamado == {"id": number, "status": "resolvido", "pergunta": NO_ANSWER, "historico": [],
                       "resposta_equipe": "Não vendemos.", "resposta_editada_em": None}
    assert another.get("/chat/estado").json() == {"entrou": True, "chamados": [], "pedidos": []}
    assert visitor.get("/chat/estado").json() == {"entrou": False, "chamados": [], "pedidos": []}


def test_logging_in_later_links_the_ticket_to_the_customer(customer, browser_client, log_in_to_chat, team):
    browser, another = browser_client(), browser_client()
    number = ask_question(browser, NO_ANSWER).json()["chamado"]
    log_in_to_chat(browser, 1, [event(1)])
    assert [c["id"] for c in browser.get("/chat/estado").json()["chamados"]] == [number]
    # A ticket that already has an owner does not change hands, not even with the conversation code.
    log_in_to_chat(another, 2, [event(1)])
    assert another.get("/chat/estado").json()["chamados"] == []


def test_reopening_keeps_the_history(customer, browser_client, log_in_to_chat, team):
    browser = browser_client()
    log_in_to_chat(browser, 1)
    number = ask_question(browser, NO_ANSWER).json()["chamado"]
    route = f"/chat/chamados/{number}/reabrir"
    comentario = {"comentario": "E fogão? Meu CPF é 529.982.247-25."}
    assert browser.post(route, json=comentario).status_code == 409  # still open
    resolve(customer, team, number)
    assert browser.post(route, json={"comentario": "  "}).status_code == 422
    assert browser.post(route, json=comentario).json()["status"] == "aberto"
    assert browser.post(route, json=comentario).status_code == 409

    team_view = customer.get("/chamados", headers=team).json()["chamados"][0]
    assert team_view["resposta_equipe"] is None and team_view["resolvido_em"] is None
    assert [(f["autor"], f["texto"]) for f in team_view["historico"]] == [
        ("equipe", "Não vendemos."), ("cliente", "E fogão? Meu CPF é [CPF_1].")]
    resolve(customer, team, number, "Também não.")
    final = browser.get("/chat/estado").json()["chamados"][0]
    assert final["resposta_equipe"] == "Também não." and len(final["historico"]) == 2


def edit(customer, chamado, resposta, headers):
    return customer.put(f"/chamados/{chamado}/resposta", json={"resposta": resposta}, headers=headers)


def test_team_edits_the_answer(customer, browser_client, log_in_to_chat, team, monkeypatch):
    browser = browser_client()
    log_in_to_chat(browser, 1)
    number = ask_question(browser, NO_ANSWER).json()["chamado"]
    assert edit(customer, number, "x", team).status_code == 409  # still open
    resolve(customer, team, number, "Não vendmos.")
    assert edit(customer, number, "  ", team).status_code == 422
    assert edit(customer, 999, "x", team).status_code == 404
    assert edit(customer, number, "x", {}).status_code == 403  # the support key cannot edit
    same = edit(customer, number, "Não vendmos.", team).json()
    assert same["edicoes"] == [] and same["resposta_editada_em"] is None

    edited = edit(customer, number, " Não vendemos. ", team).json()
    assert edited["status"] == "resolvido" and edited["resposta_equipe"] == "Não vendemos."
    assert edited["resposta_editada_em"] and [f["texto"] for f in edited["edicoes"]] == ["Não vendmos."]
    state = browser.get("/chat/estado")
    shown = state.json()["chamados"][0]
    assert shown["resposta_equipe"] == "Não vendemos." and shown["resposta_editada_em"] and shown["historico"] == []
    assert "vendmos" not in state.text  # the replaced text is for the team only

    sent = []
    monkeypatch.setattr(notifications, "call_n8n", lambda url, body: sent.append(body["texto"]))
    reopened = browser.post(f"/chat/chamados/{number}/reabrir", json={"comentario": "E fogão?"})
    assert [f["texto"] for f in reopened.json()["historico"]] == ["Não vendemos.", "E fogão?"]
    assert "vendmos" not in reopened.text + sent[0]
    resolve(customer, team, number, "Também não.")
    final = customer.get("/chamados?status=resolvido", headers=team).json()["chamados"][0]
    assert final["resposta_editada_em"] is None and len(final["edicoes"]) == 1


def test_only_the_owner_reopens(customer, browser_client, log_in_to_chat, team):
    owner, another, visitor = browser_client(), browser_client(), browser_client()
    log_in_to_chat(owner, 1), log_in_to_chat(another, 2)
    number = ask_question(owner, NO_ANSWER).json()["chamado"]
    anonymous = ask_question(visitor, NO_ANSWER, 2).json()["chamado"]
    resolve(customer, team, number), resolve(customer, team, anonymous)
    body = {"comentario": "x"}
    assert another.post(f"/chat/chamados/{number}/reabrir", json=body).status_code == 404
    assert another.post(f"/chat/chamados/{anonymous}/reabrir", json=body).status_code == 404
    assert visitor.post(f"/chat/chamados/{anonymous}/reabrir", json=body).status_code == 401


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
    assert r.json()["chamado"] and "segredo" not in r.text
    assert ask_question(browser, NO_ANSWER, 2).json()["chamado"] == r.json()["chamado"]
    assert sent == [({"X-Webhook-Key": "segredo-do-webhook"},
                         {"evento_id": event(2), "mensagem": NO_ANSWER, "passe": ""})]


def test_email_on_close_and_reopen(customer, browser_client, log_in_to_chat, team, monkeypatch):
    sent = []
    monkeypatch.setattr(notifications, "call_n8n", lambda url, body: sent.append((url, body)))
    monkeypatch.setattr(get_settings(), "n8n_avisos_url", "http://n8n.example/chamado")
    browser = browser_client()
    log_in_to_chat(browser, 1)
    number = ask_question(browser, NO_ANSWER).json()["chamado"]
    sent.clear()
    resolve(customer, team, number, "Não vendemos. CPF 529.982.247-25 conferido.")
    route = f"/chat/chamados/{number}/reabrir"
    assert browser.post(route, json={"comentario": "E fogão?"}).status_code == 200
    assert browser.post(route, json={"comentario": "E fogão?"}).status_code == 409  # a refused one sends no email
    assert [c["assunto"] for _, c in sent] == [f"Chamado nº {number} encerrado", f"Chamado nº {number} reaberto"]
    assert {url for url, _ in sent} == {"http://n8n.example/chamado"}
    closed, reopened = (c["texto"] for _, c in sent)
    assert NO_ANSWER in closed and "Não vendemos." in closed and "/equipe" not in closed
    assert reopened.index(NO_ANSWER) < reopened.index("Não vendemos.") < reopened.index("E fogão?")
    assert "529.982" not in closed + reopened


def test_limit_per_visitor(browser_client, monkeypatch):
    monkeypatch.setattr(get_settings(), "limite_por_minuto", 2)
    assert [browser_client().get("/chat/estado").status_code for _ in range(3)] == [200, 200, 429]


def test_history_is_deleted_with_the_ticket(browser_client, log_in_to_chat, customer, team):
    from store_ai.retention import clean_up
    browser, banco = browser_client(), get_settings().banco
    log_in_to_chat(browser, 1)
    number = ask_question(browser, NO_ANSWER).json()["chamado"]
    resolve(customer, team, number)
    browser.post(f"/chat/chamados/{number}/reabrir", json={"comentario": "x"})
    clean_up(banco, 90, 365, delete=True)
    with sqlite3.connect(banco) as con:
        assert con.execute("SELECT count(*) FROM chamado_mensagens").fetchone() == (2,)
        con.execute("UPDATE chamados SET status = 'resolvido', resolvido_em = '2020-01-01'")
    clean_up(banco, 90, 365, delete=True)
    with sqlite3.connect(banco) as con:
        assert con.execute("SELECT count(*) FROM chamado_mensagens").fetchone() == (0,)
