import sqlite3

import pytest

from store_ai import support
from store_ai.database import prepare
from store_ai.config import get_settings
from store_ai.models import ModelUnavailable


def ask_question(customer, mensagem, event="e1", passe=None):
    return customer.post("/atendimento", json={"evento_id": event, "mensagem": mensagem}, headers=passe)


@pytest.mark.parametrize("key", ["", "errada", "chave-acentuada-ç".encode()])
def test_refuses_without_a_valid_credential(customer, key):
    assert customer.get("/metricas", headers={"X-API-Key": key}).status_code == 401


def test_answers_with_source(customer):
    r = ask_question(customer, "Quantos dias tenho para devolver um produto?").json()
    assert r["respondida"] and "30 dias" in r["resposta"]
    assert r["fontes"] == ["trocas-e-devolucoes#prazo-para-devolver"]


def test_forwards_what_it_does_not_know(customer):
    r = ask_question(customer, "Vocês vendem geladeira?").json()
    assert r["precisa_humano"] and r["fontes"] == []


def test_order_only_for_its_owner(customer, tables, log_in):
    pedido = tables[1].iloc[0]
    owner, number = int(pedido["cliente_id"]), int(pedido["pedido_id"])
    assert ask_question(customer, f"Onde está o pedido {number}?", "a", log_in(owner)).json()["fontes"] == [f"pedido#{number}"]
    another = ask_question(customer, f"Onde está o pedido {number}?", "b", log_in(owner + 1)).json()
    assert another["precisa_humano"] and str(pedido["valor"]) not in another["resposta"]


def test_repeated_event(customer):
    first_time = ask_question(customer, "Vocês aceitam Pix?").json()
    assert ask_question(customer, "Vocês aceitam Pix?").json() == first_time
    assert ask_question(customer, "Outra pergunta").status_code == 409


def test_ticket_is_idempotent(customer):
    ask_question(customer, "Vocês vendem geladeira?")
    first, second = (customer.post("/chamados", json={"evento_id": "e1"}).json() for _ in range(2))
    assert first["id"] == second["id"]
    assert first["novo"] and not second["novo"]
    ask_question(customer, "Quem ganhou a Copa do Mundo?", "e2")
    assert customer.post("/chamados", json={"evento_id": "e2"}).json()["id"] == first["id"] + 1
    assert customer.post("/chamados", json={"evento_id": "nada"}).status_code == 404


def test_usage_limit(customer, reports, monkeypatch):
    monkeypatch.setattr(get_settings(), "limite_por_minuto", 2)
    assert [customer.get("/metricas", headers=reports).status_code for _ in range(3)] == [200, 200, 429]


def test_database_does_not_store_personal_data_from_the_message(customer):
    ask_question(customer, "Sou a Maria Fernanda Costa, CPF 123.456.789-00, aceitam Pix?")
    with sqlite3.connect(get_settings().banco) as con:
        stored = str(con.execute("SELECT * FROM atendimentos").fetchall() + con.execute("SELECT * FROM metricas").fetchall())
    assert "Maria" not in stored and "123.456" not in stored


def test_metrics_and_feedback(customer, reports):
    ask_question(customer, "Vocês aceitam Pix?")
    assert customer.post("/avaliacoes", json={"evento_id": "e1", "util": True}).status_code == 204
    m = customer.get("/metricas", headers=reports).json()
    assert m["chamadas"] == 2 and m["taxa_respondida"] == 1 and m["avaliacoes_positivas"] == 1


def test_untrained_model(customer, reports):
    assert customer.get("/previsoes/vendas", headers=reports).status_code == 503


def test_llm_failure_becomes_503_without_details(customer, monkeypatch):
    def fail(*_):
        raise ModelUnavailable("detalhe interno")
    monkeypatch.setattr(support, "answer", fail)
    r = ask_question(customer, "Vocês aceitam Pix?")
    assert r.status_code == 503 and "interno" not in r.text


def test_shows_the_active_models(customer, reports):
    assert customer.get("/modelos", headers=reports).json() == {"llm": "simulado", "embeddings": "local", "prompt_versao": "v2"}


def test_root_address_opens_the_docs(customer):
    r = customer.get("/", follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "docs"


def test_ticket_stores_the_masked_question(customer):
    ask_question(customer, "Meu CPF é 529.982.247-25. Vocês vendem geladeira?")
    chamado = customer.post("/chamados", json={"evento_id": "e1"}).json()
    assert "vendem geladeira?" in chamado["mensagem_mascarada"] and "[CPF_1]" in chamado["mensagem_mascarada"]
    ask_question(customer, "Quantos dias tenho para devolver um produto?", "e2")
    with sqlite3.connect(get_settings().banco) as con:
        assert "529.982.247-25" not in "\n".join(con.iterdump())
        assert con.execute("SELECT mensagem_mascarada FROM atendimentos WHERE evento_id = 'e2'").fetchone() == (None,)


def test_old_database_gets_the_column_without_losing_tickets(tmp_path):
    path = tmp_path / "antigo.db"
    with sqlite3.connect(path) as con:
        con.execute("CREATE TABLE chamados (id INTEGER PRIMARY KEY AUTOINCREMENT, evento_id TEXT NOT NULL UNIQUE,"
                    " cliente_id INTEGER NOT NULL, motivo TEXT NOT NULL, criado_em TEXT NOT NULL,"
                    " status TEXT NOT NULL DEFAULT 'aberto')")
        con.execute("INSERT INTO chamados (evento_id, cliente_id, motivo, criado_em) VALUES ('a', 1, 'sem_resposta', 'x')")
    prepare(path)
    prepare(path)
    with sqlite3.connect(path) as con:
        assert con.execute("SELECT evento_id, status, mensagem_mascarada FROM chamados").fetchall() == [("a", "aberto", None)]


def open_ticket(customer, event, mensagem="Vocês vendem geladeira?"):
    ask_question(customer, mensagem, event)
    return customer.post("/chamados", json={"evento_id": event}).json()


def test_team_lists_and_resolves(customer, team):
    first, second = open_ticket(customer, "e1"), open_ticket(customer, "e2")
    listing = customer.get("/chamados", headers=team).json()
    assert (listing["abertos"], listing["resolvidos"]) == (2, 0)
    assert [c["id"] for c in listing["chamados"]] == [first["id"], second["id"]]

    route = f"/chamados/{first['id']}/resolver"
    assert customer.post(route, json={"resposta": "   "}, headers=team).status_code == 422
    r = customer.post(route, json={"resposta": " Não vendemos. "}, headers=team).json()
    assert r["status"] == "resolvido" and r["resposta_equipe"] == "Não vendemos." and r["resolvido_em"]
    assert [c["id"] for c in customer.get("/chamados", headers=team).json()["chamados"]] == [second["id"]]
    assert [c["id"] for c in customer.get("/chamados?status=resolvido", headers=team).json()["chamados"]] == [first["id"]]


def test_resolved_ticket_does_not_change_or_reopen(customer, team):
    route = f"/chamados/{open_ticket(customer, 'e1')['id']}/resolver"
    customer.post(route, json={"resposta": "primeira"}, headers=team)
    assert customer.post(route, json={"resposta": "segunda"}, headers=team).status_code == 409
    repeated = customer.post("/chamados", json={"evento_id": "e1"}).json()
    assert repeated["status"] == "resolvido" and repeated["resposta_equipe"] == "primeira" and not repeated["novo"]
    assert customer.post("/chamados/999/resolver", json={"resposta": "x"}, headers=team).status_code == 404


def test_only_the_team_sees_and_resolves_tickets(customer, team, reports, admin):
    route = f"/chamados/{open_ticket(customer, 'e1')['id']}/resolver"
    for key in ({}, reports):
        assert customer.get("/chamados", headers=key).status_code == 403
        assert customer.post(route, json={"resposta": "x"}, headers=key).status_code == 403
    assert ask_question(customer, "Vocês aceitam Pix?", "e2").status_code == 200
    assert customer.post("/atendimento", json={"evento_id": "e3", "mensagem": "oi"}, headers=team).status_code == 403
    assert customer.get("/chamados", headers=admin).json()["chamados"][0]["cliente_id"] is None


def test_team_page_has_no_key_or_data(customer):
    open_ticket(customer, "e1")
    r = customer.get("/equipe", headers={"X-API-Key": ""})
    nonce = r.headers["content-security-policy"].split("nonce-")[1].split("'")[0]
    assert r.status_code == 200 and f'<script nonce="{nonce}">' in r.text and "__NONCE__" not in r.text
    assert "chave-de-teste" not in r.text and "geladeira?</" not in r.text
