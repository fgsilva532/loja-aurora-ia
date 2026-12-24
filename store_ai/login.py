"""Customer login by email and single-use code. The database only stores fingerprints (HMAC)."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .database import connect
from .config import get_settings

CODE_LIFETIME = timedelta(minutes=10)
PASS_LIFETIME = timedelta(minutes=30)
MAX_ATTEMPTS = 5
CODES_PER_HOUR = 5


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def fingerprint(tipo: str, valor: str) -> str:
    """The kind separates the uses of the key: the fingerprint of a code does not work as that of a pass."""
    key = get_settings().chave_interna.get_secret_value().encode()
    return hmac.new(key, f"{tipo}|{valor}".encode(), hashlib.sha256).hexdigest()


def send_code(cliente_id: int, codigo: str) -> None:
    """Demo: shows the code in the API window. In a real store, replace it with an email."""
    print(f"\n>>> Código de acesso do cliente {cliente_id}: {codigo} (no lugar do e-mail)\n", flush=True)


def _find_customer(con, email: str) -> int | None:
    row = con.execute("SELECT cliente_id FROM clientes WHERE lower(email) = ?", (email.strip().lower(),)).fetchone()
    return row["cliente_id"] if row else None


def request_code(banco: Path, email: str) -> None:
    """Does not reveal whether the email exists or whether the hourly limit was reached."""
    now = datetime.now(UTC)
    with connect(banco) as con:
        cliente_id = _find_customer(con, email)
        if cliente_id is None:
            return
        recent = con.execute("SELECT count(*) FROM login_codigos WHERE cliente_id = ? AND criado_em > ?",
                               (cliente_id, _iso(now - timedelta(hours=1)))).fetchone()[0]
        if recent >= CODES_PER_HOUR:
            return
        codigo = f"{secrets.randbelow(10**6):06d}"
        # Only the newest code is valid.
        con.execute("UPDATE login_codigos SET usado = 1 WHERE cliente_id = ?", (cliente_id,))
        con.execute("INSERT INTO login_codigos (cliente_id, codigo_hash, criado_em, expira_em) VALUES (?,?,?,?)",
                    (cliente_id, fingerprint("codigo", f"{cliente_id}|{codigo}"), _iso(now),
                     _iso(now + CODE_LIFETIME)))
    send_code(cliente_id, codigo)


def log_in(banco: Path, email: str, codigo: str) -> str | None:
    """Exchanges the code for a temporary pass. Returns None on any failure, without saying which."""
    now = datetime.now(UTC)
    with connect(banco) as con:
        cliente_id = _find_customer(con, email)
        if cliente_id is None:
            return None
        # Counts the attempt before checking, so simultaneous requests gain no extra attempts.
        row = con.execute(
            "UPDATE login_codigos SET tentativas = tentativas + 1"
            " WHERE cliente_id = ? AND usado = 0 AND expira_em > ? AND tentativas < ? RETURNING id, codigo_hash",
            (cliente_id, _iso(now), MAX_ATTEMPTS)).fetchone()
        if not row or not hmac.compare_digest(row["codigo_hash"], fingerprint("codigo", f"{cliente_id}|{codigo}")):
            return None
        con.execute("UPDATE login_codigos SET usado = 1 WHERE id = ?", (row["id"],))
        passe = secrets.token_urlsafe(32)
        con.execute("INSERT INTO login_passes VALUES (?,?,?)",
                    (fingerprint("passe", passe), cliente_id, _iso(now + PASS_LIFETIME)))
    return passe


def log_out(banco: Path, passe: str) -> None:
    with connect(banco) as con:
        con.execute("DELETE FROM login_passes WHERE passe_hash = ?", (fingerprint("passe", passe),))


def customer_from_pass(banco: Path, passe: str | None) -> int | None:
    if not passe:
        return None
    with connect(banco) as con:
        row = con.execute("SELECT cliente_id FROM login_passes WHERE passe_hash = ? AND expira_em > ?",
                            (fingerprint("passe", passe), _iso(datetime.now(UTC)))).fetchone()
    return row["cliente_id"] if row else None
