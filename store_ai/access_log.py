"""Access log: who did what and when, without message, name, email, key or pass."""

import time
from collections import defaultdict, deque
from pathlib import Path
from threading import Lock

from fastapi import HTTPException
from starlette.responses import JSONResponse

from .database import connect

MAX_BODY = 64 * 1024
calls: dict[str, deque[float]] = defaultdict(deque)
_lock = Lock()


def rate_limit(who: str, per_minute: int) -> None:
    """One-minute window in memory; with more than one process, use shared storage."""
    moment = time.monotonic()
    with _lock:
        for name in [n for n, queue in calls.items() if not queue or moment - queue[-1] > 60]:
            del calls[name]  # whoever stopped calling takes up no memory
        queue = calls[who]
        while queue and moment - queue[0] > 60:
            queue.popleft()
        if len(queue) >= per_minute:
            raise HTTPException(429, "Muitas requisições. Tente em instantes.", headers={"Retry-After": "60"})
        queue.append(moment)


def record(db: Path, moment: str, role: str, customer_id: int | None, method: str, route: str, status: int) -> None:
    with connect(db) as con:
        con.execute("INSERT INTO access_log (created_at, role, customer_id, method, route, status, allowed)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (moment, role, customer_id, method, route, status, status not in (401, 403)))


def count_refusal(db: Path, moment: str, route: str, status: int) -> None:
    """One row per minute, route and reason: insisting without a key does not fill the database."""
    with connect(db) as con:
        con.execute("INSERT INTO refusals VALUES (?,?,?,1)"
                    " ON CONFLICT (minute, route, status) DO UPDATE SET total = total + 1", (moment[:16], route, status))


def list_entries(db: Path, limit: int) -> dict:
    with connect(db) as con:
        return {"entries": [dict(x) | {"allowed": bool(x["allowed"])} for x in con.execute(
                    "SELECT created_at, role, customer_id, method, route, status, allowed FROM access_log"
                    " ORDER BY id DESC LIMIT ?", (limit,))],
                "refusals": [dict(x) for x in con.execute(
                    "SELECT minute, route, status, total FROM refusals ORDER BY minute DESC LIMIT ?", (limit,))]}


class LimitBody:
    """Refuses large messages before holding them whole in memory."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        declared = dict(scope["headers"]).get(b"content-length", b"0")
        parts, size, end = [], 0, False
        too_big = not declared.isdigit() or int(declared) > MAX_BODY
        # The sender can omit the size, so what arrives is counted too.
        while not too_big and not end:
            part = await receive()
            if part["type"] == "http.disconnect":
                return None
            size += len(part.get("body", b""))
            parts.append(part)
            too_big, end = size > MAX_BODY, not part.get("more_body", False)
        if too_big:
            return await JSONResponse({"detail": "Mensagem grande demais."}, 413)(scope, receive, send)

        async def replay():
            return parts.pop(0) if parts else await receive()

        return await self.app(scope, replay, send)
