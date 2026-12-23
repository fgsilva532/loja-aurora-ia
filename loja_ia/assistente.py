"""Assistente de atendimento: mascara, busca nos documentos, consulta o LLM e confere a resposta."""

import re
from functools import lru_cache
from html import escape

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from .banco import buscar_pais, buscar_pedido
from .busca import Trecho, carregar_nota_minima, obter_buscador
from .config import RAIZ, obter_config
from .mascaramento import desmascarar, mascarar
from .modelos import consultar

ENCAMINHAR = "Não encontrei essa informação com segurança. Vou encaminhar a sua mensagem para uma pessoa da equipe."
PEDIR_LOGIN = "Para consultar um pedido, entre primeiro com o seu e-mail e o código de acesso."
PEDIDO = re.compile(r"(?<![\d.,-])(\d{6})(?![\d-]|[.,]\d)")


class RespostaLLM(BaseModel):
    """Resposta ao cliente, apoiada nos trechos."""

    resposta: str
    fontes: list[str] = Field(description="Ids dos trechos que sustentam a resposta.")
    respondida: bool


class Selecao(BaseModel):
    """Trechos que respondem à mensagem."""

    ids: list[str] = Field(description="Ids dos trechos que respondem à mensagem. Vazia se nenhum responde.")


class Atendimento(BaseModel):
    resposta: str
    fontes: list[str]
    respondida: bool
    precisa_humano: bool
    precisa_login: bool = False
    modo: str
    modelo: str
    prompt_versao: str
    tokens: int | None = None


@lru_cache
def carregar_prompt(versao: str) -> str:
    if not re.fullmatch(r"v\d+", versao):
        raise ValueError("Versão de prompt inválida.")
    return (RAIZ / "prompts" / f"atendimento_{versao}.md").read_text(encoding="utf-8")


def _trecho_do_pedido(mensagem: str, cliente_id: int) -> tuple[Trecho | None, bool]:
    """Devolve o pedido citado e se algum número citado não pertence ao cliente."""
    achado = PEDIDO.search(mensagem)
    if not achado:
        return None, False
    p = buscar_pedido(obter_config().banco, int(achado[1]), cliente_id)
    if p is None:
        return None, True
    texto = (f"O pedido {p['pedido_id']}, de {p['data']}, categoria {p['categoria']}, "
             f"valor {p['valor']:.2f}, está com status \"{p['status']}\". "
             f"Entrega prevista para {p['entrega_prevista']}.")
    return Trecho(f"pedido#{p['pedido_id']}", "Pedido do cliente", texto, 1.0), False


def montar_mensagens(mensagem: str, trechos: list[Trecho], versao: str) -> list:
    # O escape impede que o texto feche as marcações e se passe por instrução.
    contexto = "\n".join(f'<trecho id="{escape(t.id)}">{escape(t.texto, quote=False)}</trecho>' for t in trechos)
    return [SystemMessage(carregar_prompt(versao)),
            HumanMessage(f"<trechos>\n{contexto}\n</trechos>\n<mensagem>{escape(mensagem, quote=False)}</mensagem>")]


def _numeros(texto: str) -> set[int]:
    texto = re.sub(r"\[[A-Z_]+_\d+\]", " ", texto)
    texto = re.sub(r"(?m)^\s*\d+[.)]\s", " ", texto)  # numeração de lista não é informação
    texto = re.sub(r"(?<=\d)\.(?=\d{3}(?!\d))", "", texto)
    return {int(n) for n in re.findall(r"\d+", texto)}


def numeros_inventados(resposta: str, trechos: list[Trecho], mensagem: str) -> set[int]:
    """Prazos e valores da resposta precisam existir nos trechos ou na mensagem do cliente."""
    return _numeros(resposta) - _numeros(" ".join(t.texto for t in trechos)) - _numeros(mensagem)


LINK_OU_CONTATO = re.compile(
    # Qualquer "nome.terminação" conta como endereço: uma lista de terminações sempre deixaria alguma de fora.
    r"https?://\S+|www\.\S+|[\w.+-]+@[\w-]+\.\w+|\b[\w-]+(?:\.[\w-]+)*\.[^\W\d_]{2,}\b"
    r"|\+?\d[\d ()-]{7,}\d", re.I)
PROMESSAS = ("grátis", "gratuit", "desconto", "cupom", "brinde", "vale-compra")


def _palavras(texto: str) -> list[str]:
    return re.findall(r"\w+", texto.lower())


def _regras_reveladas(resposta: str, fontes: str, versao: str) -> bool:
    """Seis palavras seguidas das regras internas, que não estejam nas fontes, indicam vazamento."""
    regras = [linha for linha in carregar_prompt(versao).splitlines() if linha.startswith("- ")]
    sequencias = {tuple(p[i:i + 6]) for p in map(_palavras, regras) for i in range(len(p) - 5)}
    dita, permitido = _palavras(resposta), " ".join(_palavras(fontes))
    return any(tuple(dita[i:i + 6]) in sequencias and " ".join(dita[i:i + 6]) not in permitido
               for i in range(len(dita) - 5))


def conteudo_suspeito(resposta: str, trechos: list[Trecho], versao: str) -> bool:
    """Links, contatos e promessas só valem se estiverem nos trechos; o que o cliente escreveu não conta."""
    fontes = " ".join(t.texto for t in trechos).lower()
    if any(m.group().lower().rstrip(".,;)") not in fontes for m in LINK_OU_CONTATO.finditer(resposta)):
        return True
    if any(p in resposta.lower() and p not in fontes for p in PROMESSAS):
        return True
    return "<trecho" in resposta or "<mensagem" in resposta or _regras_reveladas(resposta, fontes, versao)


CANDIDATOS = 6


def _conferir(mensagem: str, candidatos: list[Trecho]) -> tuple[list[Trecho], int | None]:
    """O LLM só escolhe entre os trechos que a busca trouxe; um id desconhecido é ignorado."""
    contexto = "\n".join(f'<trecho id="{escape(t.id)}">{escape(f"{t.titulo}. {t.texto}", quote=False)}</trecho>'
                         for t in candidatos)
    regras = (RAIZ / "prompts" / "conferencia_v1.md").read_text(encoding="utf-8")
    saida, tokens = consultar(
        [SystemMessage(regras),
         HumanMessage(f"<trechos>\n{contexto}\n</trechos>\n<mensagem>{escape(mensagem, quote=False)}</mensagem>")], Selecao)
    por_id = {t.id: t for t in candidatos}
    ids = dict.fromkeys(saida.ids) if saida else {}  # sem repetição, na ordem escolhida
    return [por_id[i] for i in ids if i in por_id][:3], tokens


def _escolher_trechos(mensagem: str, cliente_id: int | None, minima: float) -> tuple[list[Trecho], int | None]:
    """Busca os trechos, descarta regras de outro país e, se ligada, pede a conferência do LLM."""
    cfg = obter_config()
    ontologia, paises, status = None, set(), None
    if cfg.ontologia == "ligada":
        from .ontologia import obter_ontologia

        ontologia = obter_ontologia()
        pais = buscar_pais(cfg.banco, cliente_id) if cliente_id is not None else None
        paises = ontologia.paises_da_pergunta(mensagem, pais)
        achado = PEDIDO.search(mensagem)
        pedido = buscar_pedido(cfg.banco, int(achado[1]), cliente_id) if achado and cliente_id is not None else None
        status = pedido["status"] if pedido else None

    # Sem ontologia e sem conferência, só os três melhores contam, como sempre foi.
    k = CANDIDATOS if ontologia or cfg.conferencia != "desligada" else 3
    candidatos = [t for t in obter_buscador().buscar(mensagem, k=k) if not ontologia or ontologia.vale(t, paises)]
    trechos, tokens = [t for t in candidatos if t.nota >= minima][:3], None
    if cfg.conferencia == "sempre" or cfg.conferencia == "duvida" and not trechos:
        trechos, tokens = _conferir(mensagem, candidatos)
    if ontologia:
        trechos = [ontologia.completar(t, paises, status) for t in trechos]
    return trechos, tokens


def responder(mensagem: str, cliente_id: int | None) -> tuple[Atendimento, dict[str, str]]:
    """Devolve a resposta ainda mascarada e o mapa para restaurar os dados na saída.

    cliente_id vem do login. Sem login, as perguntas gerais funcionam e os pedidos ficam fechados.
    """
    cfg = obter_config()
    mascarada, mapa = mascarar(mensagem)
    base = {"modo": cfg.llm_modo, "modelo": cfg.llm_id, "prompt_versao": cfg.prompt_versao}
    recusa = Atendimento(resposta=ENCAMINHAR, fontes=[], respondida=False, precisa_humano=True, **base)

    if cliente_id is None and PEDIDO.search(mascarada):
        return recusa.model_copy(update={"resposta": PEDIR_LOGIN, "precisa_humano": False, "precisa_login": True}), mapa
    pedido, pedido_negado = _trecho_do_pedido(mascarada, cliente_id) if cliente_id is not None else (None, False)
    if pedido_negado:
        return recusa, mapa
    minima = carregar_nota_minima(cfg.embeddings_id)
    trechos, tokens_conferencia = _escolher_trechos(mascarada, cliente_id, minima)
    if pedido:
        trechos.insert(0, pedido)
    if not trechos:
        return recusa.model_copy(update={"tokens": tokens_conferencia}), mapa

    saida, tokens = consultar(montar_mensagens(mascarada, trechos, cfg.prompt_versao), RespostaLLM)
    if tokens_conferencia is not None:
        tokens = (tokens or 0) + tokens_conferencia
    # Resposta sem fonte, com fonte que não foi enviada com número inventado ou com conteúdo suspeito não chega ao cliente.
    ids = {t.id for t in trechos}
    if saida is None or not saida.respondida or not saida.fontes or not set(saida.fontes) <= ids \
            or numeros_inventados(saida.resposta, trechos, mascarada) \
            or conteudo_suspeito(saida.resposta, trechos, cfg.prompt_versao):
        return recusa.model_copy(update={"tokens": tokens}), mapa
    return Atendimento(resposta=saida.resposta, fontes=saida.fontes, respondida=True,
                       precisa_humano=False, tokens=tokens, **base), mapa


def restaurar(atendimento: Atendimento, mapa: dict[str, str]) -> Atendimento:
    return atendimento.model_copy(update={"resposta": desmascarar(atendimento.resposta, mapa)})
