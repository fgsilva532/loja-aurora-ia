"""Configuração lida do ambiente ou do arquivo .env. Segredos nunca ficam no código."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

RAIZ = Path(__file__).resolve().parent.parent


def _revelar(segredo: SecretStr | None) -> str | None:
    return segredo.get_secret_value() if segredo and segredo.get_secret_value() else None


class Config(BaseSettings):
    model_config = SettingsConfigDict(env_file=RAIZ / ".env", extra="ignore")

    service_api_key: SecretStr = Field(min_length=16)
    # Fornecedor e modelo. "simulado" e "local" não têm custo; os demais usam o nome do LangChain,
    # como openai, ollama, anthropic ou google_genai.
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
    limite_por_minuto: int = 60
    banco: Path = RAIZ / "dados" / "loja.db"

    @model_validator(mode="after")
    def _conferir_modelos(self) -> "Config":
        if self.llm_modo != "simulado" and not self.llm_model:
            raise ValueError("Defina LLM_MODEL para usar um LLM real.")
        if self.embeddings_modo != "local" and not self.embeddings_model:
            raise ValueError("Defina EMBEDDINGS_MODEL para usar embeddings de um fornecedor.")
        if self.llm_modo == "openai" and not self.llm_base_url and not self.chave_llm():
            raise ValueError("Defina OPENAI_API_KEY ou LLM_API_KEY para usar a OpenAI.")
        if self.embeddings_modo == "openai" and not self.embeddings_base_url and not self.chave_embeddings():
            raise ValueError("Defina OPENAI_API_KEY ou EMBEDDINGS_API_KEY para usar a OpenAI.")
        return self

    # A chave da OpenAI só vai para a OpenAI, nunca para outro endereço ou fornecedor.
    def chave_llm(self) -> str | None:
        padrao = self.openai_api_key if self.llm_modo == "openai" and not self.llm_base_url else None
        return _revelar(self.llm_api_key or padrao) or ("sem-chave" if self.llm_base_url and self.llm_modo == "openai" else None)

    def chave_embeddings(self) -> str | None:
        padrao = self.openai_api_key if self.embeddings_modo == "openai" and not self.embeddings_base_url else None
        return _revelar(self.embeddings_api_key or padrao) or (
            "sem-chave" if self.embeddings_base_url and self.embeddings_modo == "openai" else None)

    @property
    def llm_id(self) -> str:
        return "simulado" if self.llm_modo == "simulado" else f"{self.llm_modo}:{self.llm_model}"

    @property
    def embeddings_id(self) -> str:
        return "local" if self.embeddings_modo == "local" else f"{self.embeddings_modo}:{self.embeddings_model}"


@lru_cache
def obter_config() -> Config:
    return Config()
