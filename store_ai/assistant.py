"""Support assistant: masks, searches the documents, asks the LLM and checks the answer."""

import logging
import re
from functools import lru_cache
from html import escape

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from pydantic.json_schema import SkipJsonSchema

from . import database, languages, odoo
from .search import Passage, load_min_score, get_searcher
from .config import ROOT, get_settings
from .masking import unmask, mask
from .models import ask

log = logging.getLogger("store_ai")

ORDER_NUMBER = re.compile(r"(?<![\d.,-])(\d{6})(?![\d-]|[.,]\d)")


class Answer(BaseModel):
    answer: str
    sources: list[str]
    answered: bool
    needs_human: bool
    needs_login: bool = False
    mode: str
    model: str
    prompt_version: str
    language: str = "pt"  # answers stored before the assistant spoke English were all in Portuguese
    tokens: int | None = None
    # The order looked up, so the chat can tell if it changes. It is neither returned nor stored with the answers.
    order: SkipJsonSchema[dict | None] = Field(default=None, exclude=True, repr=False)


def _read_prompt(name: str, language: str) -> str:
    return (ROOT / "prompts" / language / f"{name}.md").read_text(encoding="utf-8")


@lru_cache
def load_prompt(version: str, language: str) -> str:
    if not re.fullmatch(r"v\d+", version):
        raise ValueError("Invalid prompt version.")
    return _read_prompt(f"support_{version}", language)


def get_order(order_id: int, customer_id: int, timeout_s: float = 10) -> dict | None:
    cfg = get_settings()
    if cfg.orders_source == "odoo":
        return odoo.get_order(order_id, customer_id, timeout_s)
    return database.get_order(cfg.database_path, order_id, customer_id)


# Keys of the rules that stop applying once the order arrives. With them, the model talked about tracking to people who already had it.
ONLY_BEFORE_DELIVERY = {"entregas#rastreamento", "entregas#prazo-de-entrega-no-brasil",
                       "entregas#prazo-de-entrega-em-portugal"}


def _message_tag(message: str, language: str) -> str:
    # Escaping stops the text from closing the tags and posing as an instruction.
    tag = languages.PACKS[language].MESSAGE
    return f"<{tag}>{escape(message, quote=False)}</{tag}>"


def _passages_tag(passages: list[tuple[str, str]], language: str) -> str:
    pack = languages.PACKS[language]
    rows = "\n".join(f'<{pack.PASSAGE} id="{escape(i)}">{escape(text, quote=False)}</{pack.PASSAGE}>' for i, text in passages)
    return f"<{pack.PASSAGES}>\n{rows}\n</{pack.PASSAGES}>"


def _needs_the_team(message: str, passages: list[Passage], language: str) -> tuple[bool, int | None]:
    """Delivered order that never arrived, or arrived with a problem no document covers: only a person can solve it.

    The most common words decide at once. Otherwise the LLM reads the message, because there are many ways to say it.
    """
    pack = languages.PACKS[language]
    if pack.OTHER_TOPIC.search(message):
        return False, None
    if pack.NOT_RECEIVED.search(message):
        return True, None
    if any(t.key == "trocas-e-devolucoes#produto-com-defeito" for t in passages):
        return False, None
    if pack.ARRIVED_DAMAGED.search(message):
        return True, None
    output, tokens = ask([SystemMessage(_read_prompt("order_problem_v1", language)),
                          HumanMessage(_message_tag(message, language))], pack.REPORT)
    return bool(output and getattr(output, pack.REPORT_FIELD)), tokens


def _order_passage(p: dict, language: str) -> Passage:
    pack = languages.PACKS[language]
    return Passage(f"{pack.ORDER_ID}{p['order_id']}", pack.ORDER_TITLE, pack.order_text(p), 1.0)


def build_messages(message: str, passages: list[Passage], version: str, language: str) -> list:
    context = _passages_tag([(t.id, t.text) for t in passages], language)
    return [SystemMessage(load_prompt(version, language)), HumanMessage(f"{context}\n{_message_tag(message, language)}")]


def _numbers(text: str, language: str) -> set[int]:
    text = re.sub(r"\[[A-Z_]+_\d+\]", " ", text)
    text = re.sub(r"(?m)^\s*\d+[.)]\s", " ", text)  # list numbering is not information
    text = languages.PACKS[language].THOUSANDS.sub("", text)
    return {int(n) for n in re.findall(r"\d+", text)}


def invented_numbers(answer: str, passages: list[Passage], message: str, language: str) -> set[int]:
    """Deadlines and amounts in the answer must exist in the passages or in the customer's message."""
    return (_numbers(answer, language) - _numbers(" ".join(t.text for t in passages), language)
            - _numbers(message, language))


LINK_OR_CONTACT = re.compile(
    # Any "name.ending" counts as an address: a list of endings would always leave one out.
    r"https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.\w+|\b[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}\b"
    r"|\+?\d[\d ()-]{7,}\d", re.I)


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def _leaked_rules(answer: str, sources: str, version: str) -> bool:
    """Six words in a row from the internal rules, absent from the sources, indicate a leak."""
    # In both languages, because someone can ask for a translation of the rules.
    rules = [row for language in languages.PACKS for row in load_prompt(version, language).splitlines() if row.startswith("- ")]
    sequences = {tuple(p[i:i + 6]) for p in map(_words, rules) for i in range(len(p) - 5)}
    spoken, allowed = _words(answer), " ".join(_words(sources))
    return any(tuple(spoken[i:i + 6]) in sequences and " ".join(spoken[i:i + 6]) not in allowed
               for i in range(len(spoken) - 5))


def suspicious_content(answer: str, passages: list[Passage], version: str, language: str) -> bool:
    """Links, contacts and promises only count if they are in the passages; what the customer wrote does not."""
    sources = " ".join(t.text for t in passages).lower()
    if any(m.group().lower().rstrip(".,;)") not in sources for m in LINK_OR_CONTACT.finditer(answer)):
        return True
    pack = languages.PACKS[language]
    if any(p.lower() not in sources for p in pack.PROMISES.findall(answer)):
        return True
    return f"<{pack.PASSAGE}" in answer or f"<{pack.MESSAGE}" in answer or _leaked_rules(answer, sources, version)


CANDIDATES = 6


def _check_passages(message: str, candidates: list[Passage], language: str) -> tuple[list[Passage], int | None]:
    """The LLM only chooses among the passages the search returned; an unknown id is ignored."""
    context = _passages_tag([(t.id, f"{t.title}. {t.text}") for t in candidates], language)
    output, tokens = ask([SystemMessage(_read_prompt("check_passages_v1", language)),
                          HumanMessage(f"{context}\n{_message_tag(message, language)}")],
                         languages.PACKS[language].SELECTION)
    by_id = {t.id: t for t in candidates}
    ids = dict.fromkeys(output.ids) if output else {}  # no repeats, in the chosen order
    return [by_id[i] for i in ids if i in by_id][:3], tokens


def _choose_passages(message: str, customer_id: int | None, status: str | None,
                     language: str) -> tuple[list[Passage], int | None]:
    """Finds the passages, drops rules for another country and, if enabled, asks the LLM to check them."""
    cfg = get_settings()
    min_score = load_min_score(cfg.embeddings_id, language)
    ontology, countries = None, set()
    if cfg.ontology == "on":
        from .ontology import get_ontology

        ontology = get_ontology(language)
        country = database.get_country(cfg.database_path, customer_id) if customer_id is not None else None
        countries = ontology.question_countries(message, country)

    # Without ontology and check, only the top three count, as it has always been.
    k = CANDIDATES if ontology or cfg.passage_check != "off" else 3
    candidates = [t for t in get_searcher(language).search_for(message, k=k) if not ontology or ontology.applies(t, countries)]
    passages, tokens = [t for t in candidates if t.score >= min_score][:3], None
    if cfg.passage_check == "always" or cfg.passage_check == "when_unsure" and not passages:
        passages, tokens = _check_passages(message, candidates, language)
    if ontology:
        passages = [ontology.fill_in(t, countries, status) for t in passages]
    return passages, tokens


def answer(message: str, customer_id: int | None, conversation: str | None = None) -> tuple[Answer, dict[str, str]]:
    """Returns the answer still masked and the mapping that restores the data on the way out.

    customer_id comes from the login. Without login, general questions work and orders stay closed.
    The answer is in the language of the message; "conversation" is the language used when the message gives no hint.
    """
    cfg = get_settings()
    language = languages.choose(message, conversation)
    pack = languages.PACKS[language]
    masked, mapping = mask(message, language)
    base = {"mode": cfg.llm_mode, "model": cfg.llm_id, "prompt_version": cfg.prompt_version, "language": language}
    refusal = Answer(answer=pack.FORWARD_TO_TEAM, sources=[], answered=False, needs_human=True, **base)

    mentioned, order = ORDER_NUMBER.search(masked), None
    if customer_id is None and mentioned:
        return refusal.model_copy(update={"answer": pack.ASK_LOGIN, "needs_human": False, "needs_login": True}), mapping
    if mentioned:
        try:
            order = get_order(int(mentioned[1]), customer_id)
        except odoo.OrdersUnavailable as error:
            log.warning("Odoo lookup failed: %s", error)
            return refusal.model_copy(update={"answer": pack.ORDERS_DOWN}), mapping
        if order is None:  # it does not exist or belongs to another customer
            return refusal, mapping
        base["order"] = order
        refusal = refusal.model_copy(update={"order": order})
    passages, check_tokens = _choose_passages(masked, customer_id, order and order["status"], language)
    if order:
        if order["status"] == "delivered":
            problem, report_tokens = _needs_the_team(masked, passages, language)
            if report_tokens is not None:
                check_tokens = (check_tokens or 0) + report_tokens
            if problem:
                return refusal.model_copy(update={"answer": pack.ORDER_PROBLEM, "tokens": check_tokens}), mapping
            # If the best passage is one of these, the question is about delivery, and the others only confuse.
            passages = [] if passages and passages[0].key in ONLY_BEFORE_DELIVERY else \
                [t for t in passages if t.key not in ONLY_BEFORE_DELIVERY]
        passages.insert(0, _order_passage(order, language))
    if not passages:
        return refusal.model_copy(update={"tokens": check_tokens}), mapping

    output, tokens = ask(build_messages(masked, passages, cfg.prompt_version, language), pack.ANSWER)
    if check_tokens is not None:
        tokens = (tokens or 0) + check_tokens
    # An answer with no source, an unknown source, an invented number or suspicious content never reaches the customer.
    ids = {t.id for t in passages}
    text, sources, answered = (getattr(output, f) for f in pack.ANSWER_FIELDS) if output else ("", [], False)
    if not answered or not sources or not set(sources) <= ids \
            or invented_numbers(text, passages, masked, language) \
            or suspicious_content(text, passages, cfg.prompt_version, language):
        return refusal.model_copy(update={"tokens": tokens}), mapping
    return Answer(answer=text, sources=sources, answered=True,
                  needs_human=False, tokens=tokens, **base), mapping


def restore(support_answer: Answer, mapping: dict[str, str]) -> Answer:
    return support_answer.model_copy(update={"answer": unmask(support_answer.answer, mapping)})
