"""SQLite database that stands in for the company system (customers, orders and tickets)."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS atendimentos (
    evento_id TEXT PRIMARY KEY, criado_em TEXT NOT NULL, cliente_id INTEGER NOT NULL,
    pedido_hash TEXT NOT NULL, resposta_json TEXT NOT NULL,
    mensagem_mascarada TEXT
);
CREATE TABLE IF NOT EXISTS chamados (
    id INTEGER PRIMARY KEY AUTOINCREMENT, evento_id TEXT NOT NULL UNIQUE,
    cliente_id INTEGER NOT NULL, motivo TEXT NOT NULL, criado_em TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'aberto', mensagem_mascarada TEXT, resposta_equipe TEXT,
    resolvido_em TEXT, resposta_editada_em TEXT
);
CREATE TABLE IF NOT EXISTS chamado_mensagens (
    id INTEGER PRIMARY KEY, chamado_id INTEGER NOT NULL, autor TEXT NOT NULL,
    texto TEXT NOT NULL, criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pedidos_acompanhados (
    cliente_id INTEGER NOT NULL, pedido_id INTEGER NOT NULL, status TEXT NOT NULL,
    criado_em TEXT NOT NULL, aviso TEXT, mudou_em TEXT, PRIMARY KEY (cliente_id, pedido_id)
);
CREATE TABLE IF NOT EXISTS metricas (
    id INTEGER PRIMARY KEY AUTOINCREMENT, criado_em TEXT NOT NULL, rota TEXT NOT NULL,
    status INTEGER NOT NULL, latencia_ms REAL NOT NULL, modo TEXT, modelo TEXT,
    prompt_versao TEXT, respondida INTEGER, tokens INTEGER
);
CREATE TABLE IF NOT EXISTS avaliacoes_usuario (
    evento_id TEXT PRIMARY KEY, util INTEGER NOT NULL, criado_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_codigos (
    id INTEGER PRIMARY KEY, cliente_id INTEGER NOT NULL, codigo_hash TEXT NOT NULL,
    criado_em TEXT NOT NULL, expira_em TEXT NOT NULL,
    tentativas INTEGER NOT NULL DEFAULT 0, usado INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS login_passes (
    passe_hash TEXT PRIMARY KEY, cliente_id INTEGER NOT NULL, expira_em TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS acessos (
    id INTEGER PRIMARY KEY, criado_em TEXT NOT NULL, papel TEXT NOT NULL, cliente_id INTEGER,
    metodo TEXT NOT NULL, rota TEXT NOT NULL, status INTEGER NOT NULL, permitido INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS recusas (
    minuto TEXT NOT NULL, rota TEXT NOT NULL, status INTEGER NOT NULL, total INTEGER NOT NULL,
    PRIMARY KEY (minuto, rota, status)
);
"""
NEW_COLUMNS = {"atendimentos": ("mensagem_mascarada",),
                 "chamados": ("mensagem_mascarada", "resposta_equipe", "resolvido_em", "resposta_editada_em")}
NO_LOGIN = 0  # cliente_id of the answers given without login


@contextmanager
def connect(path: Path) -> Iterator[sqlite3.Connection]:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def prepare(path: Path) -> None:
    with connect(path) as con:
        con.executescript(SCHEMA)
        # Databases created before these columns get them here, without losing records.
        for table, new_columns in NEW_COLUMNS.items():
            existing = {row["name"] for row in con.execute(f"PRAGMA table_info({table})")}
            for column in new_columns:
                if column not in existing:
                    con.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")


def get_country(path: Path, cliente_id: int) -> str | None:
    with connect(path) as con:
        row = con.execute("SELECT pais FROM clientes WHERE cliente_id = ?", (cliente_id,)).fetchone()
    return row["pais"] if row else None


def get_order(path: Path, pedido_id: int, cliente_id: int) -> dict | None:
    """Only returns the order if it belongs to the customer: the authorization is in the query."""
    with connect(path) as con:
        row = con.execute(
            "SELECT pedido_id, data, categoria, valor, status, entrega_prevista "
            "FROM pedidos WHERE pedido_id = ? AND cliente_id = ?",
            (pedido_id, cliente_id),
        ).fetchone()
    return dict(row) if row else None
