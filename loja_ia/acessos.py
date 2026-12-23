"""Registro de acessos: quem fez o quê e quando, sem mensagem, nome, e-mail, chave ou passe."""

import time
from collections import defaultdict, deque
from pathlib import Path
from threading import Lock

from fastapi import HTTPException
from starlette.responses import JSONResponse

from .banco import conectar

LIMITE_CORPO = 64 * 1024
chamadas: dict[str, deque[float]] = defaultdict(deque)
_trava = Lock()


def limitar(quem: str, por_minuto: int) -> None:
    """Janela de um minuto na memória; com mais de um processo, use um armazenamento comum."""
    momento = time.monotonic()
    with _trava:
        for nome in [n for n, fila in chamadas.items() if not fila or momento - fila[-1] > 60]:
            del chamadas[nome]  # quem parou de chamar não ocupa memória
        fila = chamadas[quem]
        while fila and momento - fila[0] > 60:
            fila.popleft()
        if len(fila) >= por_minuto:
            raise HTTPException(429, "Muitas requisições. Tente em instantes.", headers={"Retry-After": "60"})
        fila.append(momento)


def registrar(banco: Path, momento: str, papel: str, cliente_id: int | None, metodo: str, rota: str, status: int) -> None:
    with conectar(banco) as con:
        con.execute("INSERT INTO acessos (criado_em, papel, cliente_id, metodo, rota, status, permitido)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (momento, papel, cliente_id, metodo, rota, status, status not in (401, 403)))


def contar_recusa(banco: Path, momento: str, rota: str, status: int) -> None:
    """Uma linha por minuto, rota e motivo: insistir sem chave não enche o banco."""
    with conectar(banco) as con:
        con.execute("INSERT INTO recusas VALUES (?,?,?,1)"
                    " ON CONFLICT (minuto, rota, status) DO UPDATE SET total = total + 1", (momento[:16], rota, status))


def listar(banco: Path, limite: int) -> dict:
    with conectar(banco) as con:
        return {"acessos": [dict(x) | {"permitido": bool(x["permitido"])} for x in con.execute(
                    "SELECT criado_em, papel, cliente_id, metodo, rota, status, permitido FROM acessos"
                    " ORDER BY id DESC LIMIT ?", (limite,))],
                "recusas": [dict(x) for x in con.execute(
                    "SELECT minuto, rota, status, total FROM recusas ORDER BY minuto DESC LIMIT ?", (limite,))]}


class LimitarCorpo:
    """Recusa mensagens grandes antes de guardá-las inteiras na memória."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        declarado = dict(scope["headers"]).get(b"content-length", b"0")
        partes, tamanho, fim = [], 0, False
        grande = not declarado.isdigit() or int(declarado) > LIMITE_CORPO
        # Quem envia pode omitir o tamanho, então o que chega também é contado.
        while not grande and not fim:
            parte = await receive()
            if parte["type"] == "http.disconnect":
                return None
            tamanho += len(parte.get("body", b""))
            partes.append(parte)
            grande, fim = tamanho > LIMITE_CORPO, not parte.get("more_body", False)
        if grande:
            return await JSONResponse({"detail": "Mensagem grande demais."}, 413)(scope, receive, send)

        async def repetir():
            return partes.pop(0) if partes else await receive()

        return await self.app(scope, repetir, send)
