"""Support assistant: masks, searches the documents, asks the LLM and checks the answer."""

import logging
import re
from datetime import date
from functools import lru_cache
from html import escape

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from pydantic.json_schema import SkipJsonSchema

from . import database, odoo
from .search import Passage, load_min_score, get_searcher
from .config import ROOT, get_settings
from .masking import unmask, mask
from .models import ask

log = logging.getLogger("store_ai")

FORWARD_TO_TEAM = "Não encontrei essa informação com segurança. Vou encaminhar a sua mensagem para uma pessoa da equipe."
ASK_LOGIN = "Para consultar um pedido, entre primeiro com o seu e-mail e o código de acesso."
ORDERS_DOWN = "O sistema de pedidos não respondeu agora. A sua pergunta vai para uma pessoa da equipe."
ORDER_PROBLEM = ("Sinto muito pelo problema com o seu pedido. "
                       "A sua mensagem vai para uma pessoa da equipe, que vai verificar o que aconteceu.")
ORDER_NUMBER = re.compile(r"(?<![\d.,-])(\d{6})(?![\d-]|[.,]\d)")


class RespostaLLM(BaseModel):
    """Resposta ao cliente, apoiada nos trechos."""

    resposta: str
    fontes: list[str] = Field(description="Ids dos trechos que sustentam a resposta.")
    respondida: bool


class Selecao(BaseModel):
    """Trechos que respondem à mensagem."""

    ids: list[str] = Field(description="Ids dos trechos que respondem à mensagem. Vazia se nenhum responde.")


class Relato(BaseModel):
    """O que o cliente conta sobre um pedido entregue."""

    problema: bool = Field(description="O cliente relata que o pedido não chegou ou veio com problema.")


class Answer(BaseModel):
    resposta: str
    fontes: list[str]
    respondida: bool
    precisa_humano: bool
    precisa_login: bool = False
    modo: str
    modelo: str
    prompt_versao: str
    tokens: int | None = None
    # The order looked up, so the chat can tell if it changes. It is neither returned nor stored with the answers.
    pedido: SkipJsonSchema[dict | None] = Field(default=None, exclude=True, repr=False)


@lru_cache
def load_prompt(version: str) -> str:
    if not re.fullmatch(r"v\d+", version):
        raise ValueError("Invalid prompt version.")
    return (ROOT / "prompts" / f"atendimento_{version}.md").read_text(encoding="utf-8")


def get_order(pedido_id: int, cliente_id: int, timeout_s: float = 10) -> dict | None:
    cfg = get_settings()
    if cfg.pedidos_origem == "odoo":
        return odoo.get_order(pedido_id, cliente_id, timeout_s)
    return database.get_order(cfg.banco, pedido_id, cliente_id)


# Rules that stop applying once the order arrives. With them, the model talked about tracking to people who already had it.
ONLY_BEFORE_DELIVERY = {"entregas#rastreamento", "entregas#prazo-de-entrega-no-brasil",
                       "entregas#prazo-de-entrega-em-portugal"}


# "I did not get the invoice" or "the refund has not arrived" have their own rule and are not about the parcel.
OTHER_TOPIC = re.compile(r"\b(?:nota fiscal|nota|fatura|recibo|reembolso|estorno|dinheiro|etiqueta|c[oó]digo|e-?mail|pontos)\b", re.I)
NOT_RECEIVED = re.compile(
    r"\b(?:n[aã]o|nunca|nada|nem|ningu[eé]m)\b[^.!?;]{0,30}\b(?:receb\w+|cheg\w+|entreg\w+|aparec\w+|veio|vieram)\b"
    r"|\b(?:receb\w+|cheg\w+|entreg\w+|aparec\w+|veio) (?:nada|coisa nenhuma)\b"
    r"|\b(?:perd(?:eu|ido|ida)|extravi\w+|sumi(?:u|ram|do|da)|desaparec\w+|roub\w+|furt\w+)\b", re.I)
ARRIVED_DAMAGED = re.compile(
    r"\b(?:defeit\w+|rasg\w+|quebr\w+|danific\w+|estrag\w+|avari\w+|manchad\w+|furad\w+|descol\w+|descostur\w+"
    r"|partid[oa]s?|errad[oa]s?|incomplet\w+|falt(?:a|ou|am|aram|ando)|amassad\w+|violad\w+|suj[oa]s?)\b", re.I)


def _needs_the_team(mensagem: str, passages: list[Passage]) -> tuple[bool, int | None]:
    """Delivered order that never arrived, or arrived with a problem no document covers: only a person can solve it.

    The most common words decide at once. Otherwise the LLM reads the message, because there are many ways to say it.
    """
    if OTHER_TOPIC.search(mensagem):
        return False, None
    if NOT_RECEIVED.search(mensagem):
        return True, None
    if any(t.id == "trocas-e-devolucoes#produto-com-defeito" for t in passages):
        return False, None
    if ARRIVED_DAMAGED.search(mensagem):
        return True, None
    rules = (ROOT / "prompts" / "problema_v1.md").read_text(encoding="utf-8")
    output, tokens = ask(
        [SystemMessage(rules), HumanMessage(f"<mensagem>{escape(mensagem, quote=False)}</mensagem>")], Relato)
    return bool(output and output.problema), tokens


def format_date(iso: str) -> str:
    """2026-12-02 becomes 02/12/2026, because the model copies the date as it receives it."""
    return f"{date.fromisoformat(str(iso)[:10]):%d/%m/%Y}" if iso else "não informada"  # Odoo accepts an empty date


def _order_passage(p: dict) -> Passage:
    texto = f"O pedido {p['pedido_id']}, de {format_date(p['data'])}, categoria {p['categoria']}, valor {p['valor']:.2f}, "
    if p["status"] == "entregue":
        texto += "já foi entregue. Se você não o recebeu ou se ele veio com problema, fale com a nossa equipe."
    else:
        texto += f"está com status \"{p['status']}\". Entrega prevista para {format_date(p['entrega_prevista'])}."
    return Passage(f"pedido#{p['pedido_id']}", "Pedido do cliente", texto, 1.0)


def build_messages(mensagem: str, passages: list[Passage], version: str) -> list:
    # Escaping stops the text from closing the tags and posing as an instruction.
    context = "\n".join(f'<trecho id="{escape(t.id)}">{escape(t.texto, quote=False)}</trecho>' for t in passages)
    return [SystemMessage(load_prompt(version)),
            HumanMessage(f"<trechos>\n{context}\n</trechos>\n<mensagem>{escape(mensagem, quote=False)}</mensagem>")]


def _numbers(texto: str) -> set[int]:
    texto = re.sub(r"\[[A-Z_]+_\d+\]", " ", texto)
    texto = re.sub(r"(?m)^\s*\d+[.)]\s", " ", texto)  # list numbering is not information
    texto = re.sub(r"(?<=\d)\.(?=\d{3}(?!\d))", "", texto)
    return {int(n) for n in re.findall(r"\d+", texto)}


def invented_numbers(resposta: str, passages: list[Passage], mensagem: str) -> set[int]:
    """Deadlines and amounts in the answer must exist in the passages or in the customer's message."""
    return _numbers(resposta) - _numbers(" ".join(t.texto for t in passages)) - _numbers(mensagem)


LINK_OR_CONTACT = re.compile(
    # Any "name.ending" counts as an address: a list of endings would always leave one out.
    r"https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.\w+|\b[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}\b"
    r"|\+?\d[\d ()-]{7,}\d", re.I)
PROMISES = ("grátis", "gratuit", "desconto", "cupom", "brinde", "vale-compra")


def _words(texto: str) -> list[str]:
    return re.findall(r"\w+", texto.lower())


def _leaked_rules(resposta: str, fontes: str, version: str) -> bool:
    """Six words in a row from the internal rules, absent from the sources, indicate a leak."""
    rules = [row for row in load_prompt(version).splitlines() if row.startswith("- ")]
    sequences = {tuple(p[i:i + 6]) for p in map(_words, rules) for i in range(len(p) - 5)}
    spoken, allowed = _words(resposta), " ".join(_words(fontes))
    return any(tuple(spoken[i:i + 6]) in sequences and " ".join(spoken[i:i + 6]) not in allowed
               for i in range(len(spoken) - 5))


def suspicious_content(resposta: str, passages: list[Passage], version: str) -> bool:
    """Links, contacts and promises only count if they are in the passages; what the customer wrote does not."""
    fontes = " ".join(t.texto for t in passages).lower()
    if any(m.group().lower().rstrip(".,;)") not in fontes for m in LINK_OR_CONTACT.finditer(resposta)):
        return True
    if any(p in resposta.lower() and p not in fontes for p in PROMISES):
        return True
    return "<trecho" in resposta or "<mensagem" in resposta or _leaked_rules(resposta, fontes, version)


CANDIDATES = 6


def _check_passages(mensagem: str, candidates: list[Passage]) -> tuple[list[Passage], int | None]:
    """The LLM only chooses among the passages the search returned; an unknown id is ignored."""
    context = "\n".join(f'<trecho id="{escape(t.id)}">{escape(f"{t.title}. {t.texto}", quote=False)}</trecho>'
                         for t in candidates)
    rules = (ROOT / "prompts" / "conferencia_v1.md").read_text(encoding="utf-8")
    output, tokens = ask(
        [SystemMessage(rules),
         HumanMessage(f"<trechos>\n{context}\n</trechos>\n<mensagem>{escape(mensagem, quote=False)}</mensagem>")], Selecao)
    by_id = {t.id: t for t in candidates}
    ids = dict.fromkeys(output.ids) if output else {}  # no repeats, in the chosen order
    return [by_id[i] for i in ids if i in by_id][:3], tokens


def _choose_passages(mensagem: str, cliente_id: int | None, status: str | None,
                      min_score: float) -> tuple[list[Passage], int | None]:
    """Finds the passages, drops rules for another country and, if enabled, asks the LLM to check them."""
    cfg = get_settings()
    ontologia, countries = None, set()
    if cfg.ontologia == "ligada":
        from .ontology import get_ontology

        ontologia = get_ontology()
        country = database.get_country(cfg.banco, cliente_id) if cliente_id is not None else None
        countries = ontologia.question_countries(mensagem, country)

    # Without ontology and check, only the top three count, as it has always been.
    k = CANDIDATES if ontologia or cfg.conferencia != "desligada" else 3
    candidates = [t for t in get_searcher().search_for(mensagem, k=k) if not ontologia or ontologia.applies(t, countries)]
    passages, tokens = [t for t in candidates if t.score >= min_score][:3], None
    if cfg.conferencia == "sempre" or cfg.conferencia == "duvida" and not passages:
        passages, tokens = _check_passages(mensagem, candidates)
    if ontologia:
        passages = [ontologia.fill_in(t, countries, status) for t in passages]
    return passages, tokens


def answer(mensagem: str, cliente_id: int | None) -> tuple[Answer, dict[str, str]]:
    """Returns the answer still masked and the mapping that restores the data on the way out.

    cliente_id comes from the login. Without login, general questions work and orders stay closed.
    """
    cfg = get_settings()
    masked, mapping = mask(mensagem)
    base = {"modo": cfg.llm_modo, "modelo": cfg.llm_id, "prompt_versao": cfg.prompt_versao}
    refusal = Answer(resposta=FORWARD_TO_TEAM, fontes=[], respondida=False, precisa_humano=True, **base)

    mentioned, pedido = ORDER_NUMBER.search(masked), None
    if cliente_id is None and mentioned:
        return refusal.model_copy(update={"resposta": ASK_LOGIN, "precisa_humano": False, "precisa_login": True}), mapping
    if mentioned:
        try:
            pedido = get_order(int(mentioned[1]), cliente_id)
        except odoo.OrdersUnavailable as error:
            log.warning("Odoo lookup failed: %s", error)
            return refusal.model_copy(update={"resposta": ORDERS_DOWN}), mapping
        if pedido is None:  # it does not exist or belongs to another customer
            return refusal, mapping
        base["pedido"] = pedido
        refusal = refusal.model_copy(update={"pedido": pedido})
    min_score = load_min_score(cfg.embeddings_id)
    passages, check_tokens = _choose_passages(masked, cliente_id, pedido and pedido["status"], min_score)
    if pedido:
        if pedido["status"] == "entregue":
            problema, report_tokens = _needs_the_team(masked, passages)
            if report_tokens is not None:
                check_tokens = (check_tokens or 0) + report_tokens
            if problema:
                return refusal.model_copy(update={"resposta": ORDER_PROBLEM, "tokens": check_tokens}), mapping
            # If the best passage is one of these, the question is about delivery, and the others only confuse.
            passages = [] if passages and passages[0].id in ONLY_BEFORE_DELIVERY else \
                [t for t in passages if t.id not in ONLY_BEFORE_DELIVERY]
        passages.insert(0, _order_passage(pedido))
    if not passages:
        return refusal.model_copy(update={"tokens": check_tokens}), mapping

    output, tokens = ask(build_messages(masked, passages, cfg.prompt_versao), RespostaLLM)
    if check_tokens is not None:
        tokens = (tokens or 0) + check_tokens
    # An answer with no source, an unknown source, an invented number or suspicious content never reaches the customer.
    ids = {t.id for t in passages}
    if output is None or not output.respondida or not output.fontes or not set(output.fontes) <= ids \
            or invented_numbers(output.resposta, passages, masked) \
            or suspicious_content(output.resposta, passages, cfg.prompt_versao):
        return refusal.model_copy(update={"tokens": tokens}), mapping
    return Answer(resposta=output.resposta, fontes=output.fontes, respondida=True,
                       precisa_humano=False, tokens=tokens, **base), mapping


def restore(support_answer: Answer, mapping: dict[str, str]) -> Answer:
    return support_answer.model_copy(update={"resposta": unmask(support_answer.resposta, mapping)})
