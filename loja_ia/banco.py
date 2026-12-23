"""Banco SQLite que simula o sistema da empresa (clientes, pedidos e chamados)."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

ESQUEMA = """
CREATE TABLE IF NOT EXISTS atendimentos (
    evento_id TEXT PRIMARY KEY, criado_em TEXT NOT NULL, cliente_id INTEGER NOT NULL,
    pedido_hash TEXT NOT NULL, resposta_json TEXT NOT NULL,
    mensagem_mascarada TEXT
);
CREATE TABLE IF NOT EXISTS chamados (
    id INTEGER PRIMARY KEY AUTOINCREMENT, evento_id TEXT NOT NULL UNIQUE,
    cliente_id INTEGER NOT NULL, motivo TEXT NOT NULL, criado_em TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'aberto', mensagem_mascarada TEXT
);
CREATE TABLE IF NOT EXISTS metricas (
    id INTEGER PRIMARY KEY AUTOINCREMENT, criado_em TEXT NOT NULL, rota TEXT NOT NULL,
    status INTEGER NOT NULL, latencia_ms REAL NOT NULL, modo TEXT, modelo TEXT,
    prompt_versao TEXT, respondida INTEGER, tokens INTEGER
);
CREATE TABLE IF NOT EXISTS avaliacoes_usuario (
    evento_id TEXT PRIMARY KEY, util INTEGER NOT NULL, criado_em TEXT NOT NULL
);
"""


@contextmanager
def conectar(caminho: Path) -> Iterator[sqlite3.Connection]:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(caminho, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


def preparar(caminho: Path) -> None:
    with conectar(caminho) as con:
        con.executescript(ESQUEMA)
        # Bancos criados antes desta coluna a recebem aqui, sem perder os registros.
        for tabela in ("atendimentos", "chamados"):
            colunas = {linha["name"] for linha in con.execute(f"PRAGMA table_info({tabela})")}
            if "mensagem_mascarada" not in colunas:
                con.execute(f"ALTER TABLE {tabela} ADD COLUMN mensagem_mascarada TEXT")


def buscar_pedido(caminho: Path, pedido_id: int, cliente_id: int) -> dict | None:
    """Só devolve o pedido se ele pertencer ao cliente: a autorização fica na consulta."""
    with conectar(caminho) as con:
        linha = con.execute(
            "SELECT pedido_id, data, categoria, valor, status, entrega_prevista "
            "FROM pedidos WHERE pedido_id = ? AND cliente_id = ?",
            (pedido_id, cliente_id),
        ).fetchone()
    return dict(linha) if linha else None
