"""The two languages of the assistant. Each module holds the texts, word rules and formats of one language.

The language of each answer comes from the words of the message, without an LLM: it is fast, and always decides the same way.
"""

import re
from types import ModuleType

from . import en, pt

PACKS: dict[str, ModuleType] = {"pt": pt, "en": en}
DEFAULT = "pt"

# Words used in only one of the two languages. Words that exist in both ("a", "as", "do", "me", "no") are left out,
# and so are the ones that Portuguese speakers borrow, such as "status", "site", "link" and "online".
PORTUGUESE = frozenset("""
    o os um uma uns umas de da dos das em na nos nas ao aos à às pelo pela pelos pelas para pra pro com sem por e ou mas que se
    eu você vocês ele ela eles elas nós meu meus minha minhas seu seus sua suas isso isto esse essa este esta aquele aquela
    não nao sim já ainda só também muito mais menos quando quanto quantos quanta quantas qual quais onde como quem porque porquê
    é são foi era ser está estou estão tá tem têm tenho tive ter há vai vou veio vem fica ficou pode posso podem consigo quero queria
    gostaria preciso faço fazer faz fiz dá sei saber
    recebi receber chegou chega chegar chegaram comprei comprar compra compras paguei pagar pagamento devolver devolução trocar troca
    cancelar pedido pedidos encomenda entrega entregas entregue entregar envio enviar enviado frete reembolso estorno dinheiro senha
    cartão boleto nota fiscal fatura endereço morada conta cadastro produto produtos tamanho sapato sapatos tênis bota roupa camisa
    prazo dia dias hoje ontem amanhã mês loja atendente pessoa humano ajuda grátis desconto
    olá oi bom boa tarde noite obrigado obrigada por favor
""".split())
ENGLISH = frozenset("""
    the an my mine your yours his her its our their this that these those i you he she it we they them
    is are am was were be been being isn't aren't wasn't i'm i've i'd i'll it's what's where's you're don't doesn't didn't can't
    won't haven't hasn't does did have has had will would can could should may might must
    and or but not if of to from with without for in on at by about into than then there here
    how what when where which who why much many long any some still yet already just only also
    get got getting give want need like know tell take takes find see use ask help please thanks thank hello hi hey good morning
    order orders ordered ordering delivery deliver delivered shipping ship shipped shipment package parcel arrive arrived arrives arriving
    received receive bought buy purchase pay paid paying payment return returns returning returned refund refunds refunded exchange
    exchanges cancel canceled cancelled change changed password account address invoice receipt card money size sizes shoes shoe boots
    clothes shirt dress warranty broken damaged defective wrong missing late delayed lost store shop someone person human days day
    today yesterday tomorrow week weeks month months free discount track where's points installments instalments
""".split())
_ACCENTS = re.compile(r"[ãõçâêôáéíóúà]")


def detect(text: str) -> str | None:
    """The language of the message, or None when it gives no hint: only a number, a name, a borrowed word or a tie."""
    text = re.sub(r"\S+@\S+|https?://\S+|\[[A-Z_]+_\d+\]", " ", text.lower().replace("’", "'"))
    words = re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)?", text)
    portuguese = sum(w in PORTUGUESE or (w not in ENGLISH and bool(_ACCENTS.search(w))) for w in words)
    english = sum(w in ENGLISH for w in words)
    if portuguese == english:
        return None
    return "pt" if portuguese > english else "en"


def choose(text: str, conversation: str | None = None) -> str:
    """Very short messages, such as "126978?", follow the language of the conversation."""
    return detect(text) or (conversation if conversation in PACKS else DEFAULT)
