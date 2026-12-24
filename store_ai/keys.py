"""Creates the missing keys in .env without touching the other lines. Run: python -m store_ai.keys

A .env with the old Portuguese names gets the current ones, with the same values.
"""

import re
import secrets
from pathlib import Path

from .config import ROOT

KEYS = ("SERVICE_API_KEY", "TEAM_API_KEY", "REPORTS_API_KEY", "ADMIN_API_KEY", "INTERNAL_KEY")

OLD_NAMES = {"EQUIPE_API_KEY": "TEAM_API_KEY", "RELATORIOS_API_KEY": "REPORTS_API_KEY", "CHAVE_INTERNA": "INTERNAL_KEY",
             "N8N_AVISOS_URL": "N8N_NOTIFICATIONS_URL", "LLM_MODO": "LLM_MODE", "LLM_TEMPO_LIMITE": "LLM_TIMEOUT",
             "EMBEDDINGS_MODO": "EMBEDDINGS_MODE", "PROMPT_VERSAO": "PROMPT_VERSION", "ONTOLOGIA": "ONTOLOGY",
             "CONFERENCIA": "PASSAGE_CHECK", "PEDIDOS_ORIGEM": "ORDERS_SOURCE", "LIMITE_POR_MINUTO": "REQUESTS_PER_MINUTE",
             "RETENCAO_DIAS": "RETENTION_DAYS", "RETENCAO_METRICAS_DIAS": "METRICS_RETENTION_DAYS", "BANCO": "DATABASE_PATH"}
OLD_VALUES = {"LLM_MODE": {"simulado": "simulated"}, "ONTOLOGY": {"ligada": "on", "desligada": "off"},
              "PASSAGE_CHECK": {"desligada": "off", "duvida": "when_unsure", "sempre": "always"},
              "ORDERS_SOURCE": {"banco": "database"}}


def _replace(text: str, name: str, value: str) -> str:
    row = re.compile(rf"^{name}[ \t]*=.*$", re.M)
    new_line = f"{name}={value}"
    return row.sub(lambda _: new_line, text, count=1) if row.search(text) else text.rstrip("\n") + f"\n{new_line}\n"


def _save(env: Path, text: str) -> None:
    env.write_text(text, encoding="utf-8")
    env.chmod(0o600)  # only the file owner can read it; on Windows, the folder permissions apply


def store(name: str, value: str, env: Path = ROOT / ".env") -> None:
    """Puts a value in .env without touching the other lines."""
    if not value or "\n" in value:
        raise ValueError(f"Invalid value for {name}.")
    _save(env, _replace(env.read_text(encoding="utf-8"), name, value))


def _translate(text: str) -> str:
    def line(m: re.Match) -> str:
        name = OLD_NAMES[m[1]]
        value = m[3].strip()
        return f"{name}{m[2]}{OLD_VALUES.get(name, {}).get(value, value)}"

    return re.sub(rf"^({'|'.join(OLD_NAMES)})([ \t]*=[ \t]*)(.*)$", line, text, flags=re.M)


def fill_in(env: Path = ROOT / ".env", example: Path = ROOT / ".env.example") -> list[str]:
    """Returns the names of the keys created. The values are never shown."""
    original = (env if env.exists() else example).read_text(encoding="utf-8")
    text, created = _translate(original), []
    for name in KEYS:
        found = re.search(rf"^{name}[ \t]*=[ \t]*(.*)$", text, re.M)
        if found and found[1].strip():
            continue
        text = _replace(text, name, secrets.token_urlsafe(32))
        created.append(name)
    if text != original:
        _save(env, text)
    return created


def main() -> None:
    created = fill_in()
    print("Keys created in .env: " + ", ".join(created) if created else "The .env already has every key.")


if __name__ == "__main__":
    main()
