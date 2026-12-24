import sqlite3

import pytest

from store_ai import support
from store_ai.config import get_settings
from store_ai.models import ModelUnavailable


def ask_question(customer, message, event="e1", customer_pass=None):
    return customer.post("/support", json={"event_id": event, "message": message}, headers=customer_pass)


@pytest.mark.parametrize("key", ["", "errada", "chave-acentuada-ç".encode()])
def test_refuses_without_a_valid_credential(customer, key):
    assert customer.get("/metrics", headers={"X-API-Key": key}).status_code == 401


def test_answers_with_source(customer):
    r = ask_question(customer, "Quantos dias tenho para devolver um produto?").json()
    assert r["answered"] and "30 dias" in r["answer"]
    assert r["sources"] == ["trocas-e-devolucoes#prazo-para-devolver"]


def test_forwards_what_it_does_not_know(customer):
    r = ask_question(customer, "Vocês vendem geladeira?").json()
    assert r["needs_human"] and r["sources"] == []


def test_order_only_for_its_owner(customer, tables, log_in):
    order = tables[1].iloc[0]
    owner, number = int(order["customer_id"]), int(order["order_id"])
    assert ask_question(customer, f"Onde está o pedido {number}?", "a", log_in(owner)).json()["sources"] == [f"pedido#{number}"]
    another = ask_question(customer, f"Onde está o pedido {number}?", "b", log_in(owner + 1)).json()
    assert another["needs_human"] and str(order["amount"]) not in another["answer"]


def test_repeated_event(customer):
    first_time = ask_question(customer, "Vocês aceitam Pix?").json()
    assert ask_question(customer, "Vocês aceitam Pix?").json() == first_time
    assert ask_question(customer, "Outra pergunta").status_code == 409


def test_ticket_is_idempotent(customer):
    ask_question(customer, "Vocês vendem geladeira?")
    first, second = (customer.post("/tickets", json={"event_id": "e1"}).json() for _ in range(2))
    assert first["id"] == second["id"]
    assert first["is_new"] and not second["is_new"]
    ask_question(customer, "Quem ganhou a Copa do Mundo?", "e2")
    assert customer.post("/tickets", json={"event_id": "e2"}).json()["id"] == first["id"] + 1
    assert customer.post("/tickets", json={"event_id": "nada"}).status_code == 404


def test_usage_limit(customer, reports, monkeypatch):
    monkeypatch.setattr(get_settings(), "requests_per_minute", 2)
    assert [customer.get("/metrics", headers=reports).status_code for _ in range(3)] == [200, 200, 429]


def test_database_does_not_store_personal_data_from_the_message(customer):
    ask_question(customer, "Sou a Maria Fernanda Costa, CPF 123.456.789-00, aceitam Pix?")
    with sqlite3.connect(get_settings().database_path) as con:
        stored = str(con.execute("SELECT * FROM support_requests").fetchall() + con.execute("SELECT * FROM metrics").fetchall())
    assert "Maria" not in stored and "123.456" not in stored


def test_metrics_and_feedback(customer, reports):
    ask_question(customer, "Vocês aceitam Pix?")
    assert customer.post("/feedback", json={"event_id": "e1", "helpful": True}).status_code == 204
    m = customer.get("/metrics", headers=reports).json()
    assert m["calls"] == 2 and m["answered_rate"] == 1 and m["positive_feedback"] == 1


def test_untrained_model(customer, reports):
    assert customer.get("/forecasts/sales", headers=reports).status_code == 503


def test_llm_failure_becomes_503_without_details(customer, monkeypatch):
    def fail(*_):
        raise ModelUnavailable("detalhe interno")
    monkeypatch.setattr(support, "answer", fail)
    r = ask_question(customer, "Vocês aceitam Pix?")
    assert r.status_code == 503 and "interno" not in r.text


def test_shows_the_active_models(customer, reports):
    assert customer.get("/models", headers=reports).json() == {"llm": "simulated", "embeddings": "local", "prompt_version": "v2"}


def test_root_address_opens_the_docs(customer):
    r = customer.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "docs"


def test_ticket_stores_the_masked_question(customer):
    ask_question(customer, "Meu CPF é 529.982.247-25. Vocês vendem geladeira?")
    ticket = customer.post("/tickets", json={"event_id": "e1"}).json()
    assert "vendem geladeira?" in ticket["masked_message"] and "[CPF_1]" in ticket["masked_message"]
    ask_question(customer, "Quantos dias tenho para devolver um produto?", "e2")
    with sqlite3.connect(get_settings().database_path) as con:
        assert "529.982.247-25" not in "\n".join(con.iterdump())
        assert con.execute("SELECT masked_message FROM support_requests WHERE event_id = 'e2'").fetchone() == (None,)


def open_ticket(customer, event, message="Vocês vendem geladeira?"):
    ask_question(customer, message, event)
    return customer.post("/tickets", json={"event_id": event}).json()


def test_team_lists_and_resolves(customer, team):
    first, second = open_ticket(customer, "e1"), open_ticket(customer, "e2")
    listing = customer.get("/tickets", headers=team).json()
    assert (listing["open"], listing["resolved"]) == (2, 0)
    assert [c["id"] for c in listing["tickets"]] == [first["id"], second["id"]]

    route = f"/tickets/{first['id']}/resolve"
    assert customer.post(route, json={"answer": "   "}, headers=team).status_code == 422
    r = customer.post(route, json={"answer": " Não vendemos. "}, headers=team).json()
    assert r["status"] == "resolved" and r["team_answer"] == "Não vendemos." and r["resolved_at"]
    assert [c["id"] for c in customer.get("/tickets", headers=team).json()["tickets"]] == [second["id"]]
    assert [c["id"] for c in customer.get("/tickets?status=resolved", headers=team).json()["tickets"]] == [first["id"]]


def test_resolved_ticket_does_not_change_or_reopen(customer, team):
    route = f"/tickets/{open_ticket(customer, 'e1')['id']}/resolve"
    customer.post(route, json={"answer": "first"}, headers=team)
    assert customer.post(route, json={"answer": "segunda"}, headers=team).status_code == 409
    repeated = customer.post("/tickets", json={"event_id": "e1"}).json()
    assert repeated["status"] == "resolved" and repeated["team_answer"] == "first" and not repeated["is_new"]
    assert customer.post("/tickets/999/resolve", json={"answer": "x"}, headers=team).status_code == 404


def test_only_the_team_sees_and_resolves_tickets(customer, team, reports, admin):
    route = f"/tickets/{open_ticket(customer, 'e1')['id']}/resolve"
    for key in ({}, reports):
        assert customer.get("/tickets", headers=key).status_code == 403
        assert customer.post(route, json={"answer": "x"}, headers=key).status_code == 403
    assert ask_question(customer, "Vocês aceitam Pix?", "e2").status_code == 200
    assert customer.post("/support", json={"event_id": "e3", "message": "oi"}, headers=team).status_code == 403
    assert customer.get("/tickets", headers=admin).json()["tickets"][0]["customer_id"] is None


def test_team_page_has_no_key_or_data(customer):
    open_ticket(customer, "e1")
    r = customer.get("/team", headers={"X-API-Key": ""})
    nonce = r.headers["content-security-policy"].split("nonce-")[1].split("'")[0]
    assert r.status_code == 200 and f'<script nonce="{nonce}">' in r.text and "__NONCE__" not in r.text
    assert "chave-de-teste" not in r.text and "geladeira?</" not in r.text
