"""Assistente de atendimento: mascara, busca nos documentos, consulta o LLM e confere a resposta."""

import logging
import re
from datetime import date
from functools import lru_cache
from html import escape

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field
from pydantic.json_schema import SkipJsonSchema

from . import banco, odoo
from .busca import Trecho, carregar_nota_minima, obter_buscador
from .config import RAIZ, obter_config
from .mascaramento import desmascarar, mascarar
from .modelos import consultar

log = logging.getLogger("loja_ia")

ENCAMINHAR = "Não encontrei essa informação com segurança. Vou encaminhar a sua mensagem para uma pessoa da equipe."
PEDIR_LOGIN = "Para consultar um pedido, entre primeiro com o seu e-mail e o código de acesso."
PEDIDOS_FORA_DO_AR = "O sistema de pedidos não respondeu agora. A sua pergunta vai para uma pessoa da equipe."
PEDIDO_COM_PROBLEMA = ("Sinto muito pelo problema com o seu pedido. "
                       "A sua mensagem vai para uma pessoa da equipe, que vai verificar o que aconteceu.")
PEDIDO = re.compile(r"(?<![\d.,-])(\d{6})(?![\d-]|[.,]\d)")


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
    # O pedido consultado, para o chat avisar se ele mudar. Não sai nas respostas nem é guardado com elas.
    pedido: SkipJsonSchema[dict | None] = Field(default=None, exclude=True, repr=False)


@lru_cache
def carregar_prompt(versao: str) -> str:
    if not re.fullmatch(r"v\d+", versao):
        raise ValueError("Versão de prompt inválida.")
    return (RAIZ / "prompts" / f"atendimento_{versao}.md").read_text(encoding="utf-8")


def buscar_pedido(pedido_id: int, cliente_id: int, tempo_limite: float = 10) -> dict | None:
    cfg = obter_config()
    if cfg.pedidos_origem == "odoo":
        return odoo.buscar_pedido(pedido_id, cliente_id, tempo_limite)
    return banco.buscar_pedido(cfg.banco, pedido_id, cliente_id)


# Regras que deixam de valer quando o pedido chega. Com elas, o modelo falava de rastreio para quem já recebeu.
SO_ANTES_DA_ENTREGA = {"entregas#rastreamento", "entregas#prazo-de-entrega-no-brasil",
                       "entregas#prazo-de-entrega-em-portugal"}


# "Não recebi a nota fiscal" ou "o reembolso não chegou" têm regra própria e não falam da encomenda.
OUTRO_ASSUNTO = re.compile(r"\b(?:nota fiscal|nota|fatura|recibo|reembolso|estorno|dinheiro|etiqueta|c[oó]digo|e-?mail|pontos)\b", re.I)
NAO_CHEGOU = re.compile(
    r"\b(?:n[aã]o|nunca|nada|nem|ningu[eé]m)\b[^.!?;]{0,30}\b(?:receb\w+|cheg\w+|entreg\w+|aparec\w+|veio|vieram)\b"
    r"|\b(?:receb\w+|cheg\w+|entreg\w+|aparec\w+|veio) (?:nada|coisa nenhuma)\b"
    r"|\b(?:perd(?:eu|ido|ida)|extravi\w+|sumi(?:u|ram|do|da)|desaparec\w+|roub\w+|furt\w+)\b", re.I)
VEIO_COM_PROBLEMA = re.compile(
    r"\b(?:defeit\w+|rasg\w+|quebr\w+|danific\w+|estrag\w+|avari\w+|manchad\w+|furad\w+|descol\w+|descostur\w+"
    r"|partid[oa]s?|errad[oa]s?|incomplet\w+|falt(?:a|ou|am|aram|ando)|amassad\w+|violad\w+|suj[oa]s?)\b", re.I)


def _precisa_da_equipe(mensagem: str, trechos: list[Trecho]) -> tuple[bool, int | None]:
    """Pedido entregue que não chegou, ou que chegou com problema e sem regra nos documentos: só uma pessoa resolve.

    As palavras mais comuns decidem na hora. Nos outros casos, o LLM lê a mensagem, porque há muitos jeitos de contar.
    """
    if OUTRO_ASSUNTO.search(mensagem):
        return False, None
    if NAO_CHEGOU.search(mensagem):
        return True, None
    if any(t.id == "trocas-e-devolucoes#produto-com-defeito" for t in trechos):
        return False, None
    if VEIO_COM_PROBLEMA.search(mensagem):
        return True, None
    regras = (RAIZ / "prompts" / "problema_v1.md").read_text(encoding="utf-8")
    saida, tokens = consultar(
        [SystemMessage(regras), HumanMessage(f"<mensagem>{escape(mensagem, quote=False)}</mensagem>")], Relato)
    return bool(saida and saida.problema), tokens


def formatar_data(iso: str) -> str:
    """2026-12-02 vira 02/12/2026, porque o modelo copia a data como a recebe."""
    return f"{date.fromisoformat(str(iso)[:10]):%d/%m/%Y}" if iso else "não informada"  # o Odoo aceita data vazia


def _trecho_do_pedido(p: dict) -> Trecho:
    texto = f"O pedido {p['pedido_id']}, de {formatar_data(p['data'])}, categoria {p['categoria']}, valor {p['valor']:.2f}, "
    if p["status"] == "entregue":
        texto += "já foi entregue. Se você não o recebeu ou se ele veio com problema, fale com a nossa equipe."
    else:
        texto += f"está com status \"{p['status']}\". Entrega prevista para {formatar_data(p['entrega_prevista'])}."
    return Trecho(f"pedido#{p['pedido_id']}", "Pedido do cliente", texto, 1.0)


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


def _escolher_trechos(mensagem: str, cliente_id: int | None, status: str | None,
                      minima: float) -> tuple[list[Trecho], int | None]:
    """Busca os trechos, descarta regras de outro país e, se ligada, pede a conferência do LLM."""
    cfg = obter_config()
    ontologia, paises = None, set()
    if cfg.ontologia == "ligada":
        from .ontologia import obter_ontologia

        ontologia = obter_ontologia()
        pais = banco.buscar_pais(cfg.banco, cliente_id) if cliente_id is not None else None
        paises = ontologia.paises_da_pergunta(mensagem, pais)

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

    citado, pedido = PEDIDO.search(mascarada), None
    if cliente_id is None and citado:
        return recusa.model_copy(update={"resposta": PEDIR_LOGIN, "precisa_humano": False, "precisa_login": True}), mapa
    if citado:
        try:
            pedido = buscar_pedido(int(citado[1]), cliente_id)
        except odoo.PedidosIndisponiveis as erro:
            log.warning("falha na consulta ao Odoo: %s", erro)
            return recusa.model_copy(update={"resposta": PEDIDOS_FORA_DO_AR}), mapa
        if pedido is None:  # não existe ou é de outro cliente
            return recusa, mapa
        base["pedido"] = pedido
        recusa = recusa.model_copy(update={"pedido": pedido})
    minima = carregar_nota_minima(cfg.embeddings_id)
    trechos, tokens_conferencia = _escolher_trechos(mascarada, cliente_id, pedido and pedido["status"], minima)
    if pedido:
        if pedido["status"] == "entregue":
            problema, tokens_relato = _precisa_da_equipe(mascarada, trechos)
            if tokens_relato is not None:
                tokens_conferencia = (tokens_conferencia or 0) + tokens_relato
            if problema:
                return recusa.model_copy(update={"resposta": PEDIDO_COM_PROBLEMA, "tokens": tokens_conferencia}), mapa
            # Se o melhor trecho é um destes, a pergunta é sobre a entrega, e os outros só confundem.
            trechos = [] if trechos and trechos[0].id in SO_ANTES_DA_ENTREGA else \
                [t for t in trechos if t.id not in SO_ANTES_DA_ENTREGA]
        trechos.insert(0, _trecho_do_pedido(pedido))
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
