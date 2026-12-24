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


def fingerprint(kind: str, value: str) -> str:
    """The kind separates the uses of the key: the fingerprint of a code does not work as that of a pass."""
    key = get_settings().internal_key.get_secret_value().encode()
    return hmac.new(key, f"{kind}|{value}".encode(), hashlib.sha256).hexdigest()


def send_code(customer_id: int, code: str) -> None:
    """Demo: shows the code in the API window. In a real store, replace it with an email."""
    print(f"\n>>> Código de acesso do cliente {customer_id}: {code} (no lugar do e-mail)\n", flush=True)


def _find_customer(con, email: str) -> int | None:
    row = con.execute("SELECT customer_id FROM customers WHERE lower(email) = ?", (email.strip().lower(),)).fetchone()
    return row["customer_id"] if row else None


def request_code(db: Path, email: str) -> None:
    """Does not reveal whether the email exists or whether the hourly limit was reached."""
    now = datetime.now(UTC)
    with connect(db) as con:
        customer_id = _find_customer(con, email)
        if customer_id is None:
            return
        recent = con.execute("SELECT count(*) FROM login_codes WHERE customer_id = ? AND created_at > ?",
                               (customer_id, _iso(now - timedelta(hours=1)))).fetchone()[0]
        if recent >= CODES_PER_HOUR:
            return
        code = f"{secrets.randbelow(10**6):06d}"
        # Only the newest code is valid.
        con.execute("UPDATE login_codes SET used = 1 WHERE customer_id = ?", (customer_id,))
        con.execute("INSERT INTO login_codes (customer_id, code_hash, created_at, expires_at) VALUES (?,?,?,?)",
                    (customer_id, fingerprint("code", f"{customer_id}|{code}"), _iso(now),
                     _iso(now + CODE_LIFETIME)))
    send_code(customer_id, code)


def log_in(db: Path, email: str, code: str) -> str | None:
    """Exchanges the code for a temporary pass. Returns None on any failure, without saying which."""
    now = datetime.now(UTC)
    with connect(db) as con:
        customer_id = _find_customer(con, email)
        if customer_id is None:
            return None
        # Counts the attempt before checking, so simultaneous requests gain no extra attempts.
        row = con.execute(
            "UPDATE login_codes SET attempts = attempts + 1"
            " WHERE customer_id = ? AND used = 0 AND expires_at > ? AND attempts < ? RETURNING id, code_hash",
            (customer_id, _iso(now), MAX_ATTEMPTS)).fetchone()
        if not row or not hmac.compare_digest(row["code_hash"], fingerprint("code", f"{customer_id}|{code}")):
            return None
        con.execute("UPDATE login_codes SET used = 1 WHERE id = ?", (row["id"],))
        customer_pass = secrets.token_urlsafe(32)
        con.execute("INSERT INTO login_passes VALUES (?,?,?)",
                    (fingerprint("customer_pass", customer_pass), customer_id, _iso(now + PASS_LIFETIME)))
    return customer_pass


def log_out(db: Path, customer_pass: str) -> None:
    with connect(db) as con:
        con.execute("DELETE FROM login_passes WHERE pass_hash = ?", (fingerprint("customer_pass", customer_pass),))


def customer_from_pass(db: Path, customer_pass: str | None) -> int | None:
    if not customer_pass:
        return None
    with connect(db) as con:
        row = con.execute("SELECT customer_id FROM login_passes WHERE pass_hash = ? AND expires_at > ?",
                            (fingerprint("customer_pass", customer_pass), _iso(datetime.now(UTC)))).fetchone()
    return row["customer_id"] if row else None
