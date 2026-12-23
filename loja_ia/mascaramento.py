"""Mascara dados pessoais antes de o texto chegar ao modelo, aos logs ou aos embeddings."""

import re
from functools import lru_cache

import spacy

_NOME_DE_RUA = (r"(?:\d{1,2} de )?(?:(?!(?:que|onde|quero|para|pra|em|no|na|tem|leva|chega|entrega|quanto|quantos|prazo|há|"
                r"comprei|pedi|recebi|tamanho|número|numero)\b)[^\W\d_][\w'.]*,? ){1,7}?")
_NUMERO = r"(?:(?:n[º°o.]{1,2}|número|numero) ?)?\d{1,5}(?![\d.,-]*\d)(?! ?(?:dias?|horas?|anos?|meses|vezes|reais|euros|%|€))"
_COMPLEMENTO = (r"(?:,? ?(?:-|–)? ?(?:(?:apto?|apartamento|ap|casa|bloco|bl|andar|sala|lote|fração)\.? ?\w{1,5}\b"
                r"|\d{1,3} ?[º°ªo]\.? ?(?:andar|esquerdo|esq|direito|dir|dto|frente)\b\.?))*")
# Quando há um grupo "v", só ele é ocultado; o resto da frase fica para dar contexto.
PADROES = {
    "EMAIL": r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
    "IBAN": r"(?i:\b[a-z]{2}\d{2}(?: ?\d{4}){4,6}(?: ?\d{1,3})?(?: ?[a-z] ?\d)?\b)",
    "CARTAO": r"(?<!\d)(?:\d{4}[ .-]?){3}\d{1,7}(?!\d)|(?<!\d)3[47]\d{2}[ -]?\d{6}[ -]?\d{5}(?!\d)",
    "NASCIMENTO": r"(?i:\b(?:nasci|nascid[oa]|nascimento|nasc)\b[^\d\n]{0,20}"
                  r"(?P<v>\d{1,2}(?:[/.-]\d{1,2}[/.-]| de \w+ de )\d{2,4}))",
    "ENDERECO": r"(?i:\b(?:rua|avenida|av\.?|travessa|alameda|rodovia|estrada) )" + f"(?i:{_NOME_DE_RUA}{_NUMERO}{_COMPLEMENTO})"
                # Palavras comuns só contam como endereço antes de nome próprio.
                + r"|\b(?:[Rr]\.|[Ll]argo|[Pp]raça|[Qq]uinta|[Cc]alçada|[Bb]eco) (?:d[aeo]s? )?(?=[A-ZÀ-Ý])"
                + f"(?i:{_NOME_DE_RUA}{_NUMERO}{_COMPLEMENTO})",
    "CEP": r"(?<!\d)(?:\d{2}\.?\d{3}|\d{4})-\d{3}(?!\d|-\d)|(?i:\bcep\D{0,5}(?P<v>\d{8})(?!\d))",
    "CPF": r"(?<!\d)\d{3}[. ]?\d{3}[. ]?\d{3}[- ]?\d{2}(?!\d)",
    "TELEFONE_PT": r"(?<!\w)(?:(?:\+|00)351[ -]?[29]\d{2}|9[1236]\d)[ -]?\d{3}[ -]?\d{3}(?!\d)",
    "TELEFONE_BR": r"(?<!\w)(?:\+55[ -]?)?(?:\(\d{2}\)|\d{2})[ -]?9?\d{4}[ -]?\d{4}(?!\d)",
    "NIF": r"(?<!\d)[1-35689]\d{2} ?\d{3} ?\d{3}(?!\d)",
}
# O reconhecimento de nomes falha com minúsculas; estas frases cobrem o caso mais comum.
APRESENTACAO = re.compile(
    r"(?i:\b(?:meu nome é|me chamo|chamo-me|sou o|sou a))\s+"
    r"([^\W\d_]+(?:\s+(?!(?:e|que|quero|preciso|gostaria|moro|comprei|cliente)\b)[^\W\d_]+){0,3})"
)
NAO_E_NOME = {"moro", "cpf", "nif", "pedido", "olá", "bom", "boa", "cliente", "comprador", "compradora", "dono", "dona", "titular", "responsável"}


def _trocar(m: re.Match, tipo: str, marcador) -> str:
    valor = m.groupdict().get("v")
    if valor is None:
        return marcador(tipo, m.group())
    inicio, fim = m.start("v") - m.start(), m.end("v") - m.start()
    return m.group()[:inicio] + marcador(tipo, valor) + m.group()[fim:]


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
        texto = re.sub(padrao, lambda m, t=tipo: _trocar(m, t, marcador), texto)
    for nome in sorted(nomes, key=len, reverse=True):
        if nome.lower().split()[0] in NAO_E_NOME or re.search(r"[\d\[\]@]", nome):
            continue
        texto = re.sub(rf"(?<!\w){re.escape(nome)}(?!\w)", lambda m: marcador("NOME", m.group()), texto)
    return texto, mapa


def desmascarar(texto: str, mapa: dict[str, str]) -> str:
    return re.sub(r"\[[A-Z_]+_\d+\]", lambda m: mapa.get(m.group(), m.group()), texto)
