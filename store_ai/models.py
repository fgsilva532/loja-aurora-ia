"""The only place that knows model providers. The rest of the project uses only these functions.

To change models, edit the .env. Any provider supported by LangChain works,
as long as its package is installed.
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

from .config import Settings, get_settings


class ModelUnavailable(RuntimeError):
    """The model call failed, whatever the provider."""


class SimulatedModel(BaseChatModel):
    """Replaces the LLM at no cost: returns the most relevant passage, without writing or interpreting."""

    @property
    def _llm_type(self) -> str:
        return "simulated"

    def _generate(self, messages: list, stop: Any = None, run_manager: Any = None, **kwargs: Any) -> ChatResult:
        found = re.search(r'<(?:trecho|passage) id="([^"]+)">(.*?)</(?:trecho|passage)>', messages[-1].content, re.S)
        output = (unescape(found[2]).strip() if found else "", [found[1]] if found else [], bool(found))
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=json.dumps(output)))])

    def with_structured_output(self, schema: Any, *, include_raw: bool = False, **kwargs: Any) -> Any:
        def convert(msg: AIMessage) -> Any:
            # The fields come in the same order in every language: answer, sources, answered.
            value = schema.model_validate(dict(zip(schema.model_fields, json.loads(msg.content))))
            return {"raw": msg, "parsed": value, "parsing_error": None} if include_raw else value

        return self | convert


def _llm_options(cfg: Settings) -> dict[str, Any]:
    """Differences between providers. A new provider only goes here if it needs something special."""
    options: dict[str, Any] = {}
    if cfg.llm_base_url:
        options["base_url"] = cfg.llm_base_url
    if cfg.llm_mode == "ollama":
        # No prior reasoning and no sampling: faster, repeatable answers on a laptop.
        return options | {"client_kwargs": {"timeout": cfg.llm_timeout}, "reasoning": False,
                         "temperature": 0, "num_ctx": 4096, "keep_alive": "30m"}
    options |= {"timeout": cfg.llm_timeout, "max_retries": 2}
    key = cfg.llm_key()
    if key:
        options["api_key"] = key
    if cfg.llm_mode == "openai":
        # Servers that imitate OpenAI usually accept only the chat API.
        options |= {"use_responses_api": False} if cfg.llm_base_url else {"use_responses_api": True, "store": False}
    return options


def create_llm(cfg: Settings) -> BaseChatModel:
    if cfg.llm_mode == "simulated":
        return SimulatedModel()
    from langchain.chat_models import init_chat_model

    try:
        return init_chat_model(cfg.llm_model, model_provider=cfg.llm_mode, **_llm_options(cfg))
    except ImportError as error:
        raise RuntimeError(f"Install the package for provider '{cfg.llm_mode}'. Detail: {error}") from error


def create_embeddings(cfg: Settings, corpus: list[str], language: str) -> Embeddings:
    if cfg.embeddings_mode == "local":
        from .search import LocalEmbeddings

        return LocalEmbeddings(corpus, language)
    from langchain.embeddings import init_embeddings

    options: dict[str, Any] = {}
    if cfg.embeddings_base_url:
        options["base_url"] = cfg.embeddings_base_url
    key = cfg.embeddings_key()
    if key:
        options["api_key"] = key
    if cfg.embeddings_mode == "openai" and cfg.embeddings_base_url:
        options["check_embedding_ctx_length"] = False  # sends text, not OpenAI tokens
    try:
        return init_embeddings(cfg.embeddings_model, provider=cfg.embeddings_mode, **options)
    except ImportError as error:
        raise RuntimeError(f"Install the package for provider '{cfg.embeddings_mode}'. Detail: {error}") from error


@lru_cache
def get_llm() -> BaseChatModel:
    return create_llm(get_settings())


def ask(messages: list, schema: type) -> tuple[Any, int | None]:
    """Returns the validated output, or None if the model broke the format, and the tokens used."""
    llm = get_llm().with_structured_output(schema, include_raw=True)
    try:
        raw = llm.invoke(messages)
    except ValidationError:  # some providers check the format on their own
        return None, None
    except Exception as error:  # each provider has its own exceptions
        raise ModelUnavailable(type(error).__name__) from error
    usage = getattr(raw["raw"], "usage_metadata", None)
    return raw["parsed"], usage["total_tokens"] if usage else None
