"""Masks personal data before the text reaches the model, the logs or the embeddings."""

import re
from functools import lru_cache

import spacy

_STREET_NAME = (r"(?:\d{1,2} de )?(?:(?!(?:que|onde|quero|para|pra|em|no|na|tem|leva|chega|entrega|quanto|quantos|prazo|há|"
                r"comprei|pedi|recebi|tamanho|número|numero)\b)[^\W\d_][\w'.]*,? ){1,7}?")
_STREET_NUMBER = r"(?:(?:n[º°o.]{1,2}|número|numero) ?)?\d{1,5}(?![\d.,-]*\d)(?! ?(?:dias?|horas?|anos?|meses|vezes|reais|euros|%|€))"
_UNIT = (r"(?:,? ?(?:-|–)? ?(?:(?:apto?|apartamento|ap|casa|bloco|bl|andar|sala|lote|fração)\.? ?\w{1,5}\b"
                r"|\d{1,3} ?[º°ªo]\.? ?(?:andar|esquerdo|esq|direito|dir|dto|frente)\b\.?))*")
# When there is a "v" group, only it is hidden; the rest of the sentence stays for context.
PATTERNS = {
    "EMAIL": r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
    "IBAN": r"(?i:\b[a-z]{2}\d{2}(?: ?\d{4}){4,6}(?: ?\d{1,3})?(?: ?[a-z] ?\d)?\b)",
    "CARTAO": r"(?<!\d)(?:\d{4}[ .-]?){3}\d{1,7}(?!\d)|(?<!\d)3[47]\d{2}[ -]?\d{6}[ -]?\d{5}(?!\d)",
    "NASCIMENTO": r"(?i:\b(?:nasci|nascid[oa]|nascimento|nasc)\b[^\d\n]{0,20}"
                  r"(?P<v>\d{1,2}(?:[/.-]\d{1,2}[/.-]| de \w+ de )\d{2,4}))",
    "ENDERECO": r"(?i:\b(?:rua|avenida|av\.?|travessa|alameda|rodovia|estrada) )" + f"(?i:{_STREET_NAME}{_STREET_NUMBER}{_UNIT})"
                # Common words only count as an address before a proper noun.
                + r"|\b(?:[Rr]\.|[Ll]argo|[Pp]raça|[Qq]uinta|[Cc]alçada|[Bb]eco) (?:d[aeo]s? )?(?=[A-ZÀ-Ý])"
                + f"(?i:{_STREET_NAME}{_STREET_NUMBER}{_UNIT})",
    "CEP": r"(?<!\d)(?:\d{2}\.?\d{3}|\d{4})-\d{3}(?!\d|-\d)|(?i:\bcep\D{0,5}(?P<v>\d{8})(?!\d))",
    "CPF": r"(?<!\d)\d{3}[. ]?\d{3}[. ]?\d{3}[- ]?\d{2}(?!\d)",
    "TELEFONE_PT": r"(?<!\w)(?:(?:\+|00)351[ -]?[29]\d{2}|9[1236]\d)[ -]?\d{3}[ -]?\d{3}(?!\d)",
    "TELEFONE_BR": r"(?<!\w)(?:\+55[ -]?)?(?:\(\d{2}\)|\d{2})[ -]?9?\d{4}[ -]?\d{4}(?!\d)",
    "NIF": r"(?<!\d)[1-35689]\d{2} ?\d{3} ?\d{3}(?!\d)",
}
# Name recognition fails on lower case; these phrases cover the most common case.
SELF_INTRODUCTION = re.compile(
    r"(?i:\b(?:meu nome é|me chamo|chamo-me|sou o|sou a))\s+"
    r"([^\W\d_]+(?:\s+(?!(?:e|que|quero|preciso|gostaria|moro|comprei|cliente)\b)[^\W\d_]+){0,3})"
)
NOT_A_NAME = {"moro", "cpf", "nif", "pedido", "olá", "bom", "boa", "cliente", "comprador", "compradora", "dono", "dona", "titular", "responsável"}


def _replace(m: re.Match, tipo: str, placeholder) -> str:
    valor = m.groupdict().get("v")
    if valor is None:
        return placeholder(tipo, m.group())
    start, end = m.start("v") - m.start(), m.end("v") - m.start()
    return m.group()[:start] + placeholder(tipo, valor) + m.group()[end:]


@lru_cache
def portuguese_model():
    return spacy.load("pt_core_news_md", exclude=["parser", "lemmatizer"])


def mask(texto: str) -> tuple[str, dict[str, str]]:
    """Returns the masked text and the placeholder -> value mapping, which must not leave the environment."""
    mapping: dict[str, str] = {}
    seen: dict[str, str] = {}

    def placeholder(tipo: str, valor: str) -> str:
        if valor not in seen:
            seen[valor] = f"[{tipo}_{len(seen) + 1}]"
            mapping[seen[valor]] = valor
        return seen[valor]

    # Neutralizes placeholders typed by the user, which could be mistaken for ours.
    texto = re.sub(r"\[([A-Z_]+_\d+)\]", r"(\1)", texto)
    names = {m.group(1).strip() for m in SELF_INTRODUCTION.finditer(texto)}
    names |= {e.text.strip() for e in portuguese_model()(texto).ents if e.label_ == "PER"}
    for tipo, pattern in PATTERNS.items():
        texto = re.sub(pattern, lambda m, t=tipo: _replace(m, t, placeholder), texto)
    for name in sorted(names, key=len, reverse=True):
        if name.lower().split()[0] in NOT_A_NAME or re.search(r"[\d\[\]@]", name):
            continue
        texto = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", lambda m: placeholder("NOME", m.group()), texto)
    return texto, mapping


def unmask(texto: str, mapping: dict[str, str]) -> str:
    return re.sub(r"\[[A-Z_]+_\d+\]", lambda m: mapping.get(m.group(), m.group()), texto)
