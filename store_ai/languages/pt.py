"""Portuguese: what the assistant says and how it reads the customer."""

import re
from datetime import date

from pydantic import BaseModel, Field

NAME = "Portuguese"
SPACY_MODEL, PERSON = "pt_core_news_md", "PER"
# Tags around the passages and the message. The prompts mention them.
PASSAGES, PASSAGE, MESSAGE = "trechos", "trecho", "mensagem"

FORWARD_TO_TEAM = "Não encontrei essa informação com segurança. Vou encaminhar a sua mensagem para uma pessoa da equipe."
FORWARDED = "Não encontrei essa informação. Encaminhei a sua pergunta para a equipe."
ASK_LOGIN = "Para consultar um pedido, entre primeiro com o seu e-mail e o código de acesso."
ORDERS_DOWN = "O sistema de pedidos não respondeu agora. A sua pergunta vai para uma pessoa da equipe."
ORDER_PROBLEM = ("Sinto muito pelo problema com o seu pedido. "
                 "A sua mensagem vai para uma pessoa da equipe, que vai verificar o que aconteceu.")

# How the stored values are said to the customer.
STATUS_NAMES = {"awaiting_shipment": "aguardando envio", "in_transit": "em transporte", "delivered": "entregue"}
CATEGORY_NAMES = {"Footwear": "Calçados", "Clothing": "Roupas", "Accessories": "Acessórios"}
COUNTRIES = {"BR": "Brasil", "PT": "Portugal"}


# The model reads the names in these classes, so they are in the language of the prompts.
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


ANSWER, SELECTION, REPORT = RespostaLLM, Selecao, Relato
# Names of the fields, in the order: answer, sources, answered; and the one of the report.
ANSWER_FIELDS, REPORT_FIELD = ("resposta", "fontes", "respondida"), "problema"


# "I did not get the invoice" or "the refund has not arrived" have their own rule and are not about the parcel.
OTHER_TOPIC = re.compile(r"\b(?:nota fiscal|nota|fatura|recibo|reembolso|estorno|dinheiro|etiqueta|c[oó]digo|e-?mail|pontos)\b", re.I)
NOT_RECEIVED = re.compile(
    r"\b(?:n[aã]o|nunca|nada|nem|ningu[eé]m)\b[^.!?;]{0,30}\b(?:receb\w+|cheg\w+|entreg\w+|aparec\w+|veio|vieram)\b"
    r"|\b(?:receb\w+|cheg\w+|entreg\w+|aparec\w+|veio) (?:nada|coisa nenhuma)\b"
    r"|\b(?:perd(?:eu|ido|ida)|extravi\w+|sumi(?:u|ram|do|da)|desaparec\w+|roub\w+|furt\w+)\b", re.I)
ARRIVED_DAMAGED = re.compile(
    r"\b(?:defeit\w+|rasg\w+|quebr\w+|danific\w+|estrag\w+|avari\w+|manchad\w+|furad\w+|descol\w+|descostur\w+"
    r"|partid[oa]s?|errad[oa]s?|incomplet\w+|falt(?:a|ou|am|aram|ando)|amassad\w+|violad\w+|suj[oa]s?)\b", re.I)
PROMISES = re.compile(r"grátis|gratuit|desconto|cupom|brinde|vale-compra", re.I)
THOUSANDS = re.compile(r"(?<=\d)\.(?=\d{3}(?!\d))")

# Name recognition fails on lower case; these phrases cover the most common case.
SELF_INTRODUCTION = re.compile(
    r"(?i:\b(?:meu nome é|me chamo|chamo-me|sou o|sou a))\s+"
    r"([^\W\d_]+(?:\s+(?!(?:e|que|quero|preciso|gostaria|moro|comprei|cliente)\b)[^\W\d_]+){0,3})"
)
NOT_A_NAME = {"moro", "cpf", "nif", "pedido", "olá", "bom", "boa", "cliente", "comprador", "compradora", "dono", "dona", "titular", "responsável"}


def format_date(iso: str) -> str:
    """2026-12-02 becomes 02/12/2026, because the model copies the date as it receives it."""
    return f"{date.fromisoformat(str(iso)[:10]):%d/%m/%Y}" if iso else "não informada"  # Odoo accepts an empty date


ORDER_ID, ORDER_TITLE, ORDER_NAME = "pedido#", "Pedido do cliente", "Pedido"
_IF_PROBLEM = "Se você não o recebeu ou se ele veio com problema, fale com a nossa equipe."


def order_text(p: dict) -> str:
    text = f"O pedido {p['order_id']}, de {format_date(p['date'])}, categoria {CATEGORY_NAMES.get(p['category'], p['category'])}, valor {p['amount']:.2f}, "
    if p["status"] == "delivered":
        return text + f"já foi entregue. {_IF_PROBLEM}"
    return text + f"está com status \"{STATUS_NAMES.get(p['status'], p['status'])}\". Entrega prevista para {format_date(p['expected_delivery'])}."


def status_notice(p: dict) -> str:
    if p["status"] == "delivered":
        return f"O pedido {p['order_id']} foi entregue. {_IF_PROBLEM}"
    return (f"O pedido {p['order_id']} agora está com status \"{STATUS_NAMES.get(p['status'], p['status'])}\"."
            f" Entrega prevista para {format_date(p['expected_delivery'])}.")


# What the ontology adds to a passage.
def rule_note(rule: str) -> str:
    return f"Para este cliente vale: {rule}."


def payments_note(country: str, methods: list[str]) -> str:
    return f"Para este cliente, em {country}, valem: {', '.join(methods)}."


def status_note(status: str, possible: bool, action: str) -> str:
    verb = "é possível" if possible else "não é possível"
    return f'O pedido do cliente está "{status}". Por isso, neste momento, {verb} {action}.'
