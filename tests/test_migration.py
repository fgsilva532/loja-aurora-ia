"""Copy of a database with the old Portuguese names. The old structure below is the one published before the change."""

import json
import sqlite3

import pytest

from store_ai import migration
from store_ai.database import prepare

OLD = """
CREATE TABLE atendimentos (evento_id TEXT PRIMARY KEY, criado_em TEXT, cliente_id INTEGER, pedido_hash TEXT, resposta_json TEXT);
CREATE TABLE chamados (id INTEGER PRIMARY KEY AUTOINCREMENT, evento_id TEXT, cliente_id INTEGER, motivo TEXT, criado_em TEXT,
    status TEXT DEFAULT 'aberto', mensagem_mascarada TEXT, resposta_equipe TEXT, resolvido_em TEXT, resposta_editada_em TEXT);
CREATE TABLE chamado_mensagens (id INTEGER PRIMARY KEY, chamado_id INTEGER, autor TEXT, texto TEXT, criado_em TEXT);
CREATE TABLE login_passes (passe_hash TEXT PRIMARY KEY, cliente_id INTEGER, expira_em TEXT);
CREATE TABLE pedidos (pedido_id INTEGER, cliente_id INTEGER, categoria TEXT, valor REAL, atraso_dias INTEGER, reclamou INTEGER,
    data TEXT, entrega_prevista TEXT, status TEXT);
INSERT INTO chamados (id, evento_id, cliente_id, motivo, criado_em, status, resposta_equipe) VALUES
    (7, 'a', 4, 'sem_resposta', 'x', 'resolvido', 'aberto'), (9, 'b', 0, 'pedido_do_cliente', 'x', 'aberto', NULL);
DELETE FROM chamados WHERE id = 9;
INSERT INTO chamado_mensagens VALUES (1, 7, 'edicao', 'equipe', 'x');
INSERT INTO login_passes VALUES ('h', 4, '2999-01-01');
INSERT INTO pedidos VALUES (126978, 4, 'Roupas', 116.91, 0, 0, '2026-11-25', '2026-12-02', 'em transporte');
"""


@pytest.fixture
def old(tmp_path):
    path = tmp_path / "loja.db"
    with sqlite3.connect(path) as con:
        con.executescript(OLD)
        con.execute("INSERT INTO atendimentos VALUES ('a', 'x', 4, 'h', ?)", (json.dumps(
            {"resposta": "Olá", "fontes": [], "respondida": True, "precisa_humano": False, "precisa_login": False,
             "modo": "simulado", "modelo": "simulado", "prompt_versao": "v2", "tokens": None}),))
    return path


def test_records_are_copied_with_the_new_names(old, tmp_path):
    from store_ai.assistant import Answer

    before = old.read_bytes()
    prepare(tmp_path / "store.db")
    prepare(tmp_path / "store.db")  # the second time there is nothing to copy
    assert old.read_bytes() == before
    with sqlite3.connect(tmp_path / "store.db") as con:
        # What a person wrote stays as it was, even when it equals an old value.
        assert con.execute("SELECT id, reason, status, team_answer FROM tickets").fetchall() == [(7, "no_answer", "resolved", "aberto")]
        assert con.execute("SELECT author, text FROM ticket_messages").fetchall() == [("edit", "equipe")]
        assert con.execute("SELECT category, amount, status FROM orders").fetchall() == [("Clothing", 116.91, "in_transit")]
        assert con.execute("SELECT count(*) FROM login_passes").fetchone() == (0,)
        stored = Answer.model_validate_json(con.execute("SELECT answer_json FROM support_requests").fetchone()[0])
        assert stored.answer == "Olá" and stored.answered and stored.mode == stored.model == "simulated"
        con.execute("INSERT INTO tickets (event_id, customer_id, reason, created_at) VALUES ('c', 1, 'no_answer', 'x')")
        assert con.execute("SELECT id, status FROM tickets WHERE event_id = 'c'").fetchone() == (10, "open")


def test_a_failure_halfway_leaves_no_new_database(old, tmp_path, monkeypatch):
    def fail(answer):
        raise ValueError

    monkeypatch.setattr(migration, "_translate_answer", fail)
    with pytest.raises(sqlite3.OperationalError):
        prepare(tmp_path / "store.db")
    assert not (tmp_path / "store.db").exists()
