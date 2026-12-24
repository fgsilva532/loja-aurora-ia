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
COLUNAS_NOVAS = {"atendimentos": ("mensagem_mascarada",),
                 "chamados": ("mensagem_mascarada", "resposta_equipe", "resolvido_em", "resposta_editada_em")}
SEM_LOGIN = 0  # cliente_id dos atendimentos feitos sem login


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
        # Bancos criados antes destas colunas as recebem aqui, sem perder os registros.
        for tabela, novas in COLUNAS_NOVAS.items():
            existentes = {linha["name"] for linha in con.execute(f"PRAGMA table_info({tabela})")}
            for coluna in novas:
                if coluna not in existentes:
                    con.execute(f"ALTER TABLE {tabela} ADD COLUMN {coluna} TEXT")


def buscar_pais(caminho: Path, cliente_id: int) -> str | None:
    with conectar(caminho) as con:
        linha = con.execute("SELECT pais FROM clientes WHERE cliente_id = ?", (cliente_id,)).fetchone()
    return linha["pais"] if linha else None


def buscar_pedido(caminho: Path, pedido_id: int, cliente_id: int) -> dict | None:
    """Só devolve o pedido se ele pertencer ao cliente: a autorização fica na consulta."""
    with conectar(caminho) as con:
        linha = con.execute(
            "SELECT pedido_id, data, categoria, valor, status, entrega_prevista "
            "FROM pedidos WHERE pedido_id = ? AND cliente_id = ?",
            (pedido_id, cliente_id),
        ).fetchone()
    return dict(linha) if linha else None
