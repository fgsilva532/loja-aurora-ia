"""SQLite database that stands in for the company system (customers, orders and tickets)."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS support_requests (
    event_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, customer_id INTEGER NOT NULL,
    request_hash TEXT NOT NULL, answer_json TEXT NOT NULL,
    masked_message TEXT, language TEXT NOT NULL DEFAULT 'pt'
);
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open', masked_message TEXT, team_answer TEXT,
    resolved_at TEXT, answer_edited_at TEXT, language TEXT NOT NULL DEFAULT 'pt'
);
CREATE TABLE IF NOT EXISTS ticket_messages (
    id INTEGER PRIMARY KEY, ticket_id INTEGER NOT NULL, author TEXT NOT NULL,
    text TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tracked_orders (
    customer_id INTEGER NOT NULL, order_id INTEGER NOT NULL, status TEXT NOT NULL,
    created_at TEXT NOT NULL, notice TEXT, changed_at TEXT, language TEXT NOT NULL DEFAULT 'pt',
    PRIMARY KEY (customer_id, order_id)
);
CREATE TABLE IF NOT EXISTS metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, route TEXT NOT NULL,
    status INTEGER NOT NULL, latency_ms REAL NOT NULL, mode TEXT, model TEXT,
    prompt_version TEXT, answered INTEGER, tokens INTEGER
);
CREATE TABLE IF NOT EXISTS feedback (
    event_id TEXT PRIMARY KEY, helpful INTEGER NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS login_codes (
    id INTEGER PRIMARY KEY, customer_id INTEGER NOT NULL, code_hash TEXT NOT NULL,
    created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0, used INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS login_passes (
    pass_hash TEXT PRIMARY KEY, customer_id INTEGER NOT NULL, expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS access_log (
    id INTEGER PRIMARY KEY, created_at TEXT NOT NULL, role TEXT NOT NULL, customer_id INTEGER,
    method TEXT NOT NULL, route TEXT NOT NULL, status INTEGER NOT NULL, allowed INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS refusals (
    minute TEXT NOT NULL, route TEXT NOT NULL, status INTEGER NOT NULL, total INTEGER NOT NULL,
    PRIMARY KEY (minute, route, status)
);
"""
OLD_NAME = "loja.db"  # name of the database before the tables were renamed to English
NO_LOGIN = 0  # customer_id of the answers given without login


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
    old = path.with_name(OLD_NAME)
    if not path.exists() and old.exists():
        from .migration import migrate

        migrate(old, path)
    with connect(path) as con:
        con.executescript(SCHEMA)
        # Databases created before the assistant spoke English: everything in them was in Portuguese.
        for table in ("support_requests", "tickets", "tracked_orders"):
            if "language" not in {c["name"] for c in con.execute(f"PRAGMA table_info({table})")}:
                con.execute(f"ALTER TABLE {table} ADD COLUMN language TEXT NOT NULL DEFAULT 'pt'")


def get_country(path: Path, customer_id: int) -> str | None:
    with connect(path) as con:
        row = con.execute("SELECT country FROM customers WHERE customer_id = ?", (customer_id,)).fetchone()
    return row["country"] if row else None


def get_order(path: Path, order_id: int, customer_id: int) -> dict | None:
    """Only returns the order if it belongs to the customer: the authorization is in the query."""
    with connect(path) as con:
        row = con.execute(
            "SELECT order_id, date, category, amount, status, expected_delivery "
            "FROM orders WHERE order_id = ? AND customer_id = ?",
            (order_id, customer_id),
        ).fetchone()
    return dict(row) if row else None
