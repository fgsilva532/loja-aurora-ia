"""Mascara dados pessoais antes de o texto chegar ao modelo, aos logs ou aos embeddings."""

import re
from functools import lru_cache

import spacy

PADROES = {
    "EMAIL": r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
    "CPF": r"(?<!\d)\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?!\d)",
    "TELEFONE_PT": r"(?<!\w)(?:(?:\+|00)351[ -]?[29]\d{2}|9[1236]\d)[ -]?\d{3}[ -]?\d{3}(?!\d)",
    "TELEFONE_BR": r"(?<!\w)(?:\+55[ -]?)?(?:\(\d{2}\)|\d{2})[ -]?9?\d{4}[ -]?\d{4}(?!\d)",
    "NIF": r"(?<!\d)[1-35689]\d{2} ?\d{3} ?\d{3}(?!\d)",
}
# O reconhecimento de nomes falha com minúsculas; estas frases cobrem o caso mais comum.
APRESENTACAO = re.compile(
    r"(?i:\b(?:meu nome é|me chamo|chamo-me|sou o|sou a))\s+"
    r"([^\W\d_]+(?:\s+(?!(?:e|que|quero|preciso|gostaria|moro|comprei|cliente)\b)[^\W\d_]+){0,3})"
)
NAO_E_NOME = {"cpf", "nif", "pedido", "olá", "bom", "boa", "cliente", "comprador", "compradora", "dono", "dona", "titular", "responsável"}


@lru_cache
def modelo_pt():
    return spacy.load("pt_core_news_md", exclude=["parser", "lemmatizer"])


def mascarar(texto: str) -> tuple[str, dict[str, str]]:
    """Devolve o texto mascarado e o mapa marcador -> valor, que não deve sair do ambiente."""
    mapa: dict[str, str] = {}
    vistos: dict[str, str] = {}

    def marcador(tipo: str, valor: str) -> str:
        if valor not in vistos:
            vistos[valor] = f"[{tipo}_{len(vistos) + 1}]"
            mapa[vistos[valor]] = valor
        return vistos[valor]

    # Neutraliza marcadores digitados pelo usuário, que poderiam se confundir com os nossos.
    texto = re.sub(r"\[([A-Z_]+_\d+)\]", r"(\1)", texto)
    nomes = {m.group(1).strip() for m in APRESENTACAO.finditer(texto)}
    nomes |= {e.text.strip() for e in modelo_pt()(texto).ents if e.label_ == "PER"}
    for tipo, padrao in PADROES.items():
        texto = re.sub(padrao, lambda m, t=tipo: marcador(t, m.group()), texto)
    for nome in sorted(nomes, key=len, reverse=True):
        if nome.lower().split()[0] in NAO_E_NOME or re.search(r"[\d\[\]@]", nome):
            continue
        texto = re.sub(rf"(?<!\w){re.escape(nome)}(?!\w)", lambda m: marcador("NOME", m.group()), texto)
    return texto, mapa


def desmascarar(texto: str, mapa: dict[str, str]) -> str:
    return re.sub(r"\[[A-Z_]+_\d+\]", lambda m: mapa.get(m.group(), m.group()), texto)
