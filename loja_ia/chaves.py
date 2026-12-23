"""Cria no .env as chaves que faltam, sem mexer nas linhas que já existem. Execute: python -m loja_ia.chaves"""

import re
import secrets
from pathlib import Path

from .config import RAIZ

CHAVES = ("SERVICE_API_KEY", "EQUIPE_API_KEY", "RELATORIOS_API_KEY", "ADMIN_API_KEY", "CHAVE_INTERNA")


def completar(env: Path = RAIZ / ".env", exemplo: Path = RAIZ / ".env.example") -> list[str]:
    """Devolve os nomes das chaves criadas. Os valores nunca são mostrados."""
    texto = (env if env.exists() else exemplo).read_text(encoding="utf-8")
    criadas = []
    for nome in CHAVES:
        linha = re.compile(rf"^{nome}[ \t]*=[ \t]*(.*)$", re.M)
        achada = linha.search(texto)
        if achada and achada[1].strip():
            continue
        nova = f"{nome}={secrets.token_urlsafe(32)}"
        texto = linha.sub(nova, texto, count=1) if achada else texto.rstrip("\n") + f"\n{nova}\n"
        criadas.append(nome)
    if criadas:
        env.write_text(texto, encoding="utf-8")
        env.chmod(0o600)  # só o dono do arquivo lê; no Windows, valem as permissões da pasta
    return criadas


def main() -> None:
    criadas = completar()
    print("Chaves criadas no .env: " + ", ".join(criadas) if criadas else "O .env já tem todas as chaves.")


if __name__ == "__main__":
    main()
