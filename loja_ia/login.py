"""Login do cliente por e-mail e código de uso único. O banco guarda só impressões digitais (HMAC)."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .banco import conectar
from .config import obter_config

VALIDADE_CODIGO = timedelta(minutes=10)
VALIDADE_PASSE = timedelta(minutes=30)
TENTATIVAS = 5
CODIGOS_POR_HORA = 5


def _texto(momento: datetime) -> str:
    return momento.isoformat(timespec="seconds")


def impressao(tipo: str, valor: str) -> str:
    """O tipo separa os usos da chave: a impressão de um código não serve como a de um passe."""
    chave = obter_config().chave_interna.get_secret_value().encode()
    return hmac.new(chave, f"{tipo}|{valor}".encode(), hashlib.sha256).hexdigest()


def enviar_codigo(cliente_id: int, codigo: str) -> None:
    """Demonstração: mostra o código na janela da API. Em uma loja real, troque por um envio de e-mail."""
    print(f"\n>>> Código de acesso do cliente {cliente_id}: {codigo} (no lugar do e-mail)\n", flush=True)


def _cliente(con, email: str) -> int | None:
    linha = con.execute("SELECT cliente_id FROM clientes WHERE lower(email) = ?", (email.strip().lower(),)).fetchone()
    return linha["cliente_id"] if linha else None


def pedir_codigo(banco: Path, email: str) -> None:
    """Não informa se o e-mail existe nem se o limite por hora foi atingido."""
    agora = datetime.now(UTC)
    with conectar(banco) as con:
        cliente_id = _cliente(con, email)
        if cliente_id is None:
            return
        recentes = con.execute("SELECT count(*) FROM login_codigos WHERE cliente_id = ? AND criado_em > ?",
                               (cliente_id, _texto(agora - timedelta(hours=1)))).fetchone()[0]
        if recentes >= CODIGOS_POR_HORA:
            return
        codigo = f"{secrets.randbelow(10**6):06d}"
        # Só o código mais novo vale.
        con.execute("UPDATE login_codigos SET usado = 1 WHERE cliente_id = ?", (cliente_id,))
        con.execute("INSERT INTO login_codigos (cliente_id, codigo_hash, criado_em, expira_em) VALUES (?,?,?,?)",
                    (cliente_id, impressao("codigo", f"{cliente_id}|{codigo}"), _texto(agora),
                     _texto(agora + VALIDADE_CODIGO)))
    enviar_codigo(cliente_id, codigo)


def entrar(banco: Path, email: str, codigo: str) -> str | None:
    """Troca o código por um passe temporário. Devolve None em qualquer falha, sem dizer qual."""
    agora = datetime.now(UTC)
    with conectar(banco) as con:
        cliente_id = _cliente(con, email)
        if cliente_id is None:
            return None
        # Conta a tentativa antes de conferir, para que envios simultâneos não ganhem tentativas extras.
        linha = con.execute(
            "UPDATE login_codigos SET tentativas = tentativas + 1"
            " WHERE cliente_id = ? AND usado = 0 AND expira_em > ? AND tentativas < ? RETURNING id, codigo_hash",
            (cliente_id, _texto(agora), TENTATIVAS)).fetchone()
        if not linha or not hmac.compare_digest(linha["codigo_hash"], impressao("codigo", f"{cliente_id}|{codigo}")):
            return None
        con.execute("UPDATE login_codigos SET usado = 1 WHERE id = ?", (linha["id"],))
        passe = secrets.token_urlsafe(32)
        con.execute("INSERT INTO login_passes VALUES (?,?,?)",
                    (impressao("passe", passe), cliente_id, _texto(agora + VALIDADE_PASSE)))
    return passe


def sair(banco: Path, passe: str) -> None:
    with conectar(banco) as con:
        con.execute("DELETE FROM login_passes WHERE passe_hash = ?", (impressao("passe", passe),))


def cliente_do_passe(banco: Path, passe: str | None) -> int | None:
    if not passe:
        return None
    with conectar(banco) as con:
        linha = con.execute("SELECT cliente_id FROM login_passes WHERE passe_hash = ? AND expira_em > ?",
                            (impressao("passe", passe), _texto(datetime.now(UTC)))).fetchone()
    return linha["cliente_id"] if linha else None
