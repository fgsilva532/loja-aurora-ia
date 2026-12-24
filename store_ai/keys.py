"""Creates the missing keys in .env without touching existing lines. Run: python -m store_ai.keys"""

import re
import secrets
from pathlib import Path

from .config import ROOT

KEYS = ("SERVICE_API_KEY", "EQUIPE_API_KEY", "RELATORIOS_API_KEY", "ADMIN_API_KEY", "CHAVE_INTERNA")


def _replace(texto: str, name: str, valor: str) -> str:
    row = re.compile(rf"^{name}[ \t]*=.*$", re.M)
    new_line = f"{name}={valor}"
    return row.sub(lambda _: new_line, texto, count=1) if row.search(texto) else texto.rstrip("\n") + f"\n{new_line}\n"


def _save(env: Path, texto: str) -> None:
    env.write_text(texto, encoding="utf-8")
    env.chmod(0o600)  # only the file owner can read it; on Windows, the folder permissions apply


def store(name: str, valor: str, env: Path = ROOT / ".env") -> None:
    """Puts a value in .env without touching the other lines."""
    if not valor or "\n" in valor:
        raise ValueError(f"Invalid value for {name}.")
    _save(env, _replace(env.read_text(encoding="utf-8"), name, valor))


def fill_in(env: Path = ROOT / ".env", example: Path = ROOT / ".env.example") -> list[str]:
    """Returns the names of the keys created. The values are never shown."""
    texto = (env if env.exists() else example).read_text(encoding="utf-8")
    created = []
    for name in KEYS:
        found = re.search(rf"^{name}[ \t]*=[ \t]*(.*)$", texto, re.M)
        if found and found[1].strip():
            continue
        texto = _replace(texto, name, secrets.token_urlsafe(32))
        created.append(name)
    if created:
        _save(env, texto)
    return created


def main() -> None:
    created = fill_in()
    print("Keys created in .env: " + ", ".join(created) if created else "The .env already has every key.")


if __name__ == "__main__":
    main()
