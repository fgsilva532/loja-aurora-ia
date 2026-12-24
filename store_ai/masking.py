"""Masks personal data before the text reaches the model, the logs or the embeddings."""

import re
from functools import lru_cache

import spacy

from .languages import PACKS, choose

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
    "NASCIMENTO": r"(?i:\b(?:nasci|nascid[oa]|nascimento|nasc|born|birth|birthday|dob)\b[^\d\n]{0,20}"
                  r"(?P<v>\d{1,2}(?:[/.-]\d{1,2}[/.-]| de \w+ de |(?:st|nd|rd|th)? (?:of )?[a-z]{3,9},? )\d{2,4}))"
                  r"|(?i:\b(?:born|birth|birthday|dob)\b[^\d\n]{0,20}?(?P<w>(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
                  r" \d{1,2}(?:st|nd|rd|th)?,? \d{4}))",
    "ENDERECO": r"(?i:\b(?:rua|avenida|av\.?|travessa|alameda|rodovia|estrada) )" + f"(?i:{_STREET_NAME}{_STREET_NUMBER}{_UNIT})"
                # Common words only count as an address before a proper noun.
                + r"|\b(?:[Rr]\.|[Ll]argo|[Pp]raça|[Qq]uinta|[Cc]alçada|[Bb]eco) (?:d[aeo]s? )?(?=[A-ZÀ-Ý])"
                + f"(?i:{_STREET_NAME}{_STREET_NUMBER}{_UNIT})",
    # "12 Baker Street", "221B Kings Road". Brazilian and Portuguese addresses are the ones above, in any language.
    "ENDERECO_EN": r"(?i:\b\d{1,5}[a-z]? (?:[^\W\d_][\w'.]* ){1,4}?(?:street|st|road|rd|avenue|ave|lane|ln|drive|dr|boulevard|blvd|square)\b\.?"
                   r"(?:,? (?:apt|apartment|flat|unit|suite|floor)\.? ?\w{1,5}\b)?)",
    "CEP": r"(?<!\d)(?:\d{2}\.?\d{3}|\d{4})-\d{3}(?!\d|-\d)|(?i:\b(?:cep|zip code|zip|postal code|postcode)\D{0,5}(?P<v>\d{8})(?!\d))",
    "CPF": r"(?<!\d)\d{3}[. ]?\d{3}[. ]?\d{3}[- ]?\d{2}(?!\d)",
    "TELEFONE_PT": r"(?<!\w)(?:(?:\+|00)351[ -]?[29]\d{2}|9[1236]\d)[ -]?\d{3}[ -]?\d{3}(?!\d)",
    "TELEFONE_BR": r"(?<!\w)(?:\+55[ -]?)?(?:\(\d{2}\)|\d{2})[ -]?9?\d{4}[ -]?\d{4}(?!\d)",
    "NIF": r"(?<!\d)[1-35689]\d{2} ?\d{3} ?\d{3}(?!\d)",
}


def _replace(m: re.Match, kind: str, placeholder) -> str:
    group = next((g for g in ("v", "w") if m.groupdict().get(g)), None)
    if group is None:
        return placeholder(kind, m.group())
    value, start, end = m[group], m.start(group) - m.start(), m.end(group) - m.start()
    return m.group()[:start] + placeholder(kind, value) + m.group()[end:]


@lru_cache
def language_model(language: str):
    return spacy.load(PACKS[language].SPACY_MODEL, exclude=["parser", "lemmatizer"])


def mask(text: str, language: str | None = None) -> tuple[str, dict[str, str]]:
    """Returns the masked text and the placeholder -> value mapping, which must not leave the environment."""
    language = language or choose(text)
    pack = PACKS[language]
    mapping: dict[str, str] = {}
    seen: dict[str, str] = {}

    def placeholder(kind: str, value: str) -> str:
        kind = kind.removesuffix("_EN")
        if value not in seen:
            seen[value] = f"[{kind}_{len(seen) + 1}]"
            mapping[seen[value]] = value
        return seen[value]

    # Neutralizes placeholders typed by the user, which could be mistaken for ours.
    text = re.sub(r"\[([A-Z_]+_\d+)\]", r"(\1)", text)
    names = {next(filter(None, m.groups())).strip() for m in pack.SELF_INTRODUCTION.finditer(text)}
    names |= {e.text.strip() for e in language_model(language)(text).ents if e.label_ == pack.PERSON}
    for kind, pattern in PATTERNS.items():
        text = re.sub(pattern, lambda m, t=kind: _replace(m, t, placeholder), text)
    for name in sorted(names, key=len, reverse=True):
        if name.lower().split()[0] in pack.NOT_A_NAME or re.search(r"[\d\[\]@]", name):
            continue
        text = re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", lambda m: placeholder("NOME", m.group()), text)
    return text, mapping


def unmask(text: str, mapping: dict[str, str]) -> str:
    return re.sub(r"\[[A-Z_]+_\d+\]", lambda m: mapping.get(m.group(), m.group()), text)
