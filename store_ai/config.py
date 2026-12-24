"""Settings read from the environment or the .env file. Secrets never stay in the code."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parent.parent


def _reveal(secret: SecretStr | None) -> str | None:
    return secret.get_secret_value() if secret and secret.get_secret_value() else None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    # One key per role. Without the key, the role stays closed; only the support key is required.
    service_api_key: SecretStr = Field(min_length=16)
    equipe_api_key: SecretStr | None = None
    relatorios_api_key: SecretStr | None = None
    admin_api_key: SecretStr | None = None
    # Protects the fingerprints stored in the database. Changing it ends the current logins.
    chave_interna: SecretStr | None = None
    # Optional: n8n workflows that email the team. The first handles tickets opened in the chat;
    # the second, tickets closed and reopened.
    n8n_webhook_url: str = ""
    n8n_avisos_url: str = ""
    webhook_key: SecretStr | None = None
    # Provider and model. "simulado" and "local" are free; the others use the LangChain name,
    # such as openai, ollama, anthropic or google_genai.
    llm_modo: str = "simulado"
    llm_model: str = ""
    llm_base_url: str = ""
    llm_api_key: SecretStr | None = None
    llm_tempo_limite: int = 30
    embeddings_modo: str = "local"
    embeddings_model: str = ""
    embeddings_base_url: str = ""
    embeddings_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    prompt_versao: str = "v2"
    ontologia: Literal["desligada", "ligada"] = "desligada"
    # When the LLM checks the passages: never, only if none reaches the minimum score, or always.
    conferencia: Literal["desligada", "duvida", "sempre"] = "desligada"
    # Where the order status comes from: the demo database or Odoo.
    pedidos_origem: Literal["banco", "odoo"] = "banco"
    odoo_url: str = "http://127.0.0.1:8069"
    odoo_api_key: SecretStr | None = None
    limite_por_minuto: int = 60
    retencao_dias: int = Field(90, ge=1)
    retencao_metricas_dias: int = Field(365, ge=1)
    banco: Path = ROOT / "dados" / "loja.db"

    @model_validator(mode="after")
    def _check_keys(self) -> "Settings":
        if not _reveal(self.chave_interna):
            raise ValueError("CHAVE_INTERNA is missing from .env. Create the keys with: python -m store_ai.keys")
        values = [*self.keys_by_role().values(), _reveal(self.chave_interna)]
        if min(map(len, values)) < 16:
            raise ValueError("Each key needs at least 16 characters.")
        if len(set(values)) < len(values):
            raise ValueError("Each role needs a different key.")
        return self

    def keys_by_role(self) -> dict[str, str]:
        keys = {"atendimento": self.service_api_key, "equipe": self.equipe_api_key,
                  "relatorios": self.relatorios_api_key, "admin": self.admin_api_key}
        return {role: valor for role, key in keys.items() if (valor := _reveal(key))}

    @model_validator(mode="after")
    def _check_models(self) -> "Settings":
        if self.llm_modo != "simulado" and not self.llm_model:
            raise ValueError("Set LLM_MODEL to use a real LLM.")
        if self.embeddings_modo != "local" and not self.embeddings_model:
            raise ValueError("Set EMBEDDINGS_MODEL to use a provider's embeddings.")
        if self.llm_modo == "openai" and not self.llm_base_url and not self.llm_key():
            raise ValueError("Set OPENAI_API_KEY or LLM_API_KEY to use OpenAI.")
        if self.embeddings_modo == "openai" and not self.embeddings_base_url and not self.embeddings_key():
            raise ValueError("Set OPENAI_API_KEY or EMBEDDINGS_API_KEY to use OpenAI.")
        return self

    @model_validator(mode="after")
    def _check_odoo(self) -> "Settings":
        if self.pedidos_origem == "odoo" and not (self.odoo_url and _reveal(self.odoo_api_key)):
            raise ValueError("Set ODOO_URL and ODOO_API_KEY to use orders from Odoo. See odoo/README.md.")
        return self

    # The OpenAI key only goes to OpenAI, never to another address or provider.
    def llm_key(self) -> str | None:
        pattern = self.openai_api_key if self.llm_modo == "openai" and not self.llm_base_url else None
        return _reveal(self.llm_api_key or pattern) or ("sem-chave" if self.llm_base_url and self.llm_modo == "openai" else None)

    def embeddings_key(self) -> str | None:
        pattern = self.openai_api_key if self.embeddings_modo == "openai" and not self.embeddings_base_url else None
        return _reveal(self.embeddings_api_key or pattern) or (
            "sem-chave" if self.embeddings_base_url and self.embeddings_modo == "openai" else None)

    @property
    def llm_id(self) -> str:
        return "simulado" if self.llm_modo == "simulado" else f"{self.llm_modo}:{self.llm_model}"

    @property
    def embeddings_id(self) -> str:
        return "local" if self.embeddings_modo == "local" else f"{self.embeddings_modo}:{self.embeddings_model}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
