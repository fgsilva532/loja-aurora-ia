"""Cria no .env as chaves que faltam, sem mexer nas linhas que já existem. Execute: python -m loja_ia.chaves"""

import re
import secrets
from pathlib import Path

from .config import RAIZ

CHAVES = ("SERVICE_API_KEY", "EQUIPE_API_KEY", "RELATORIOS_API_KEY", "ADMIN_API_KEY", "CHAVE_INTERNA")


def _trocar(texto: str, nome: str, valor: str) -> str:
    linha = re.compile(rf"^{nome}[ \t]*=.*$", re.M)
    nova = f"{nome}={valor}"
    return linha.sub(lambda _: nova, texto, count=1) if linha.search(texto) else texto.rstrip("\n") + f"\n{nova}\n"


def _salvar(env: Path, texto: str) -> None:
    env.write_text(texto, encoding="utf-8")
    env.chmod(0o600)  # só o dono do arquivo lê; no Windows, valem as permissões da pasta


def gravar(nome: str, valor: str, env: Path = RAIZ / ".env") -> None:
    """Põe um valor no .env, sem mexer nas outras linhas."""
    if not valor or "\n" in valor:
        raise ValueError(f"Valor inválido para {nome}.")
    _salvar(env, _trocar(env.read_text(encoding="utf-8"), nome, valor))


def completar(env: Path = RAIZ / ".env", exemplo: Path = RAIZ / ".env.example") -> list[str]:
    """Devolve os nomes das chaves criadas. Os valores nunca são mostrados."""
    texto = (env if env.exists() else exemplo).read_text(encoding="utf-8")
    criadas = []
    for nome in CHAVES:
        achada = re.search(rf"^{nome}[ \t]*=[ \t]*(.*)$", texto, re.M)
        if achada and achada[1].strip():
            continue
        texto = _trocar(texto, nome, secrets.token_urlsafe(32))
        criadas.append(nome)
    if criadas:
        _salvar(env, texto)
    return criadas


def main() -> None:
    criadas = completar()
    print("Chaves criadas no .env: " + ", ".join(criadas) if criadas else "O .env já tem todas as chaves.")


if __name__ == "__main__":
    main()
