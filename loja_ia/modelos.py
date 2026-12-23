"""Único lugar que conhece fornecedores de modelos. O resto do projeto usa só estas funções.

Para trocar de modelo, mude o .env. Qualquer fornecedor aceito pelo LangChain funciona,
desde que o pacote dele esteja instalado.
"""

import json
import re
from functools import lru_cache
from html import unescape
from typing import Any

from langchain_core.embeddings import Embeddings
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import ValidationError

from .config import Config, obter_config


class ModeloIndisponivel(RuntimeError):
    """Falha ao chamar o modelo, seja qual for o fornecedor."""


class ModeloSimulado(BaseChatModel):
    """Substitui o LLM sem custo: devolve o trecho mais relevante, sem redigir nem interpretar."""

    @property
    def _llm_type(self) -> str:
        return "simulado"

    def _generate(self, messages: list, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        achado = re.search(r'<trecho id="([^"]+)">(.*?)</trecho>', messages[-1].content, re.S)
        saida = {"resposta": unescape(achado[2]).strip() if achado else "",
                 "fontes": [achado[1]] if achado else [], "respondida": bool(achado)}
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=json.dumps(saida)))])

    def with_structured_output(self, schema: Any, *, include_raw: bool = False, **kwargs: Any) -> Any:
        def converter(msg: AIMessage) -> Any:
            valor = schema.model_validate_json(msg.content)
            return {"raw": msg, "parsed": valor, "parsing_error": None} if include_raw else valor

        return self | converter


def _opcoes_llm(cfg: Config) -> dict[str, Any]:
    """Diferenças entre fornecedores. Um fornecedor novo só entra aqui se precisar de algo especial."""
    opcoes: dict[str, Any] = {}
    if cfg.llm_base_url:
        opcoes["base_url"] = cfg.llm_base_url
    if cfg.llm_modo == "ollama":
        # Sem raciocínio prévio e sem sorteio: respostas mais rápidas e repetíveis em um notebook.
        return opcoes | {"client_kwargs": {"timeout": cfg.llm_tempo_limite}, "reasoning": False,
                         "temperature": 0, "num_ctx": 4096, "keep_alive": "30m"}
    opcoes |= {"timeout": cfg.llm_tempo_limite, "max_retries": 2}
    chave = cfg.chave_llm()
    if chave:
        opcoes["api_key"] = chave
    if cfg.llm_modo == "openai":
        # Servidores que imitam a OpenAI costumam aceitar só a API de chat.
        opcoes |= {"use_responses_api": False} if cfg.llm_base_url else {"use_responses_api": True, "store": False}
    return opcoes


def criar_llm(cfg: Config) -> BaseChatModel:
    if cfg.llm_modo == "simulado":
        return ModeloSimulado()
    from langchain.chat_models import init_chat_model

    try:
        return init_chat_model(cfg.llm_model, model_provider=cfg.llm_modo, **_opcoes_llm(cfg))
    except ImportError as erro:
        raise RuntimeError(f"Instale o pacote do fornecedor '{cfg.llm_modo}'. Detalhe: {erro}") from erro


def criar_embeddings(cfg: Config, corpus: list[str]) -> Embeddings:
    if cfg.embeddings_modo == "local":
        from .busca import EmbeddingsLocais

        return EmbeddingsLocais(corpus)
    from langchain.embeddings import init_embeddings

    opcoes: dict[str, Any] = {}
    if cfg.embeddings_base_url:
        opcoes["base_url"] = cfg.embeddings_base_url
    chave = cfg.chave_embeddings()
    if chave:
        opcoes["api_key"] = chave
    if cfg.embeddings_modo == "openai" and cfg.embeddings_base_url:
        opcoes["check_embedding_ctx_length"] = False  # envia texto, não tokens da OpenAI
    try:
        return init_embeddings(cfg.embeddings_model, provider=cfg.embeddings_modo, **opcoes)
    except ImportError as erro:
        raise RuntimeError(f"Instale o pacote do fornecedor '{cfg.embeddings_modo}'. Detalhe: {erro}") from erro


@lru_cache
def obter_llm() -> BaseChatModel:
    return criar_llm(obter_config())


def consultar(mensagens: list, esquema: type) -> tuple[Any, int | None]:
    """Devolve a saída validada, ou None se o modelo não respeitou o formato, e os tokens usados."""
    llm = obter_llm().with_structured_output(esquema, include_raw=True)
    try:
        bruto = llm.invoke(mensagens)
    except ValidationError:  # alguns fornecedores conferem o formato por conta própria
        return None, None
    except Exception as erro:  # cada fornecedor tem as próprias exceções
        raise ModeloIndisponivel(type(erro).__name__) from erro
    uso = getattr(bruto["raw"], "usage_metadata", None)
    return bruto["parsed"], uso["total_tokens"] if uso else None
