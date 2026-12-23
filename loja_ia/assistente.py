"""Assistente de atendimento: mascara, busca nos documentos, consulta o LLM e confere a resposta."""

import re
from functools import lru_cache
from html import escape

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from .banco import buscar_pedido
from .busca import Trecho, carregar_nota_minima, obter_buscador
from .config import RAIZ, obter_config
from .mascaramento import desmascarar, mascarar
from .modelos import consultar

ENCAMINHAR = "Não encontrei essa informação com segurança. Vou encaminhar a sua mensagem para uma pessoa da equipe."
PEDIDO = re.compile(r"(?<![\d.,-])(\d{6})(?![\d-]|[.,]\d)")


class RespostaLLM(BaseModel):
    """Resposta ao cliente, apoiada nos trechos."""

    resposta: str
    fontes: list[str] = Field(description="Ids dos trechos que sustentam a resposta.")
    respondida: bool


class Atendimento(BaseModel):
    resposta: str
    fontes: list[str]
    respondida: bool
    precisa_humano: bool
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


def responder(mensagem: str, cliente_id: int) -> tuple[Atendimento, dict[str, str]]:
    """Devolve a resposta ainda mascarada e o mapa para restaurar os dados na saída."""
    cfg = obter_config()
    mascarada, mapa = mascarar(mensagem)
    base = {"modo": cfg.llm_modo, "modelo": cfg.llm_id, "prompt_versao": cfg.prompt_versao}
    recusa = Atendimento(resposta=ENCAMINHAR, fontes=[], respondida=False, precisa_humano=True, **base)

    pedido, pedido_negado = _trecho_do_pedido(mascarada, cliente_id)
    if pedido_negado:
        return recusa, mapa
    minima = carregar_nota_minima(cfg.embeddings_id)
    trechos = [t for t in obter_buscador().buscar(mascarada) if t.nota >= minima]
    if pedido:
        trechos.insert(0, pedido)
    if not trechos:
        return recusa, mapa

    saida, tokens = consultar(montar_mensagens(mascarada, trechos, cfg.prompt_versao), RespostaLLM)
    # Resposta sem fonte, com fonte que não foi enviada ou com número inventado não chega ao cliente.
    ids = {t.id for t in trechos}
    if saida is None or not saida.respondida or not saida.fontes or not set(saida.fontes) <= ids \
            or numeros_inventados(saida.resposta, trechos, mascarada):
        return recusa.model_copy(update={"tokens": tokens}), mapa
    return Atendimento(resposta=saida.resposta, fontes=saida.fontes, respondida=True,
                       precisa_humano=False, tokens=tokens, **base), mapa


def restaurar(atendimento: Atendimento, mapa: dict[str, str]) -> Atendimento:
    return atendimento.model_copy(update={"resposta": desmascarar(atendimento.resposta, mapa)})
