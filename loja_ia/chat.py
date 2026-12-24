"""Chat dos clientes. A página fala só com estas rotas e nunca recebe chave nem passe legível."""

import secrets
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Header, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, ConfigDict, Field

from . import acessos, atendimentos, avisos, login, pedidos
from .assistente import ENCAMINHAR
from .busca import obter_buscador
from .config import obter_config

PAGINA = (Path(__file__).parent / "chat.html").read_text(encoding="utf-8")
COOKIE = "loja_passe"
ENCAMINHADA = "Não encontrei essa informação. Encaminhei a sua pergunta para a equipe."
# Código sorteado pela página: quem não fez a conversa não consegue adivinhá-lo.
Evento = Annotated[str, Field(pattern=r"^chat-[0-9a-f]{32}$")]


class Email(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class Entrada(Email):
    codigo: str = Field(pattern=r"^\d{6}$")
    eventos: list[Evento] = Field(default=[], max_length=50)


class Pergunta(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    evento_id: Evento
    mensagem: str = Field(min_length=1, max_length=2000)


class Resposta(BaseModel):
    resposta: str
    fontes: list[str]
    respondida: bool
    precisa_login: bool
    chamado: int | None


class Avaliacao(BaseModel):
    evento_id: Evento
    util: bool


class Reabertura(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    comentario: str = Field(min_length=1, max_length=2000)


class Fala(BaseModel):
    autor: str
    texto: str
    criado_em: str


class ChamadoCliente(BaseModel):
    """Só o que interessa ao cliente."""

    id: int
    status: str
    pergunta: str | None = Field(validation_alias="mensagem_mascarada")
    historico: list[Fala]
    resposta_equipe: str | None
    resposta_editada_em: str | None


class AvisoPedido(BaseModel):
    pedido_id: int
    aviso: str
    mudou_em: str


class Estado(BaseModel):
    entrou: bool
    chamados: list[ChamadoCliente] = []
    pedidos: list[AvisoPedido] = []


def proteger(request: Request, x_chat: Annotated[str | None, Header()] = None) -> None:
    """O cabeçalho próprio impede que outro site use o cookie do cliente. O limite é por visitante."""
    request.state.papel = "chat"
    if x_chat != "1":
        raise HTTPException(403, "Pedido recusado.")
    acessos.limitar(f"chat:{request.client.host if request.client else ''}", obter_config().limite_por_minuto)


Passe = Annotated[str | None, Cookie(alias=COOKIE)]


def visitante(request: Request, passe: Passe = None) -> int | None:
    request.state.cliente_id = login.cliente_do_passe(obter_config().banco, passe)
    return request.state.cliente_id


Visitante = Annotated[int | None, Depends(visitante)]


def cliente(quem: Visitante) -> int:
    if quem is None:
        raise HTTPException(401, "A sua entrada venceu. Entre de novo.")
    return quem


Cliente = Annotated[int, Depends(cliente)]
# Fora de /docs: aquela tela é para sistemas com chave, e estas rotas são só da página.
rotas = APIRouter(prefix="/chat", include_in_schema=False)
protegidas = APIRouter(dependencies=[Depends(proteger)])


@rotas.get("")
def pagina() -> HTMLResponse:
    nonce = secrets.token_urlsafe(16)
    return HTMLResponse(PAGINA.replace("__NONCE__", nonce), headers={
        "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}';"
                                   " connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})


def nomes_das_fontes(ids: list[str]) -> list[str]:
    titulos = {t.id: t.titulo for t in obter_buscador().trechos}
    return [f"Pedido {i.removeprefix('pedido#')}" if i.startswith("pedido#") else titulos.get(i, i) for i in ids]


@protegidas.post("/mensagem")
def mensagem(pergunta: Pergunta, request: Request, quem: Visitante, passe: Passe = None) -> Resposta:
    resultado, novo = atendimentos.atender(pergunta.evento_id, pergunta.mensagem, quem)
    if novo:
        request.state.atendimento = resultado
    chamado = None
    if resultado.precisa_humano:
        if novo:
            # O fluxo do n8n abre o chamado e envia o e-mail. Sem ele, o chamado é aberto logo abaixo, sem e-mail.
            avisos.chamar_n8n(obter_config().n8n_webhook_url, {
                "evento_id": pergunta.evento_id, "mensagem": pergunta.mensagem, "passe": passe if quem and passe else ""})
        chamado = atendimentos.abrir_chamado(pergunta.evento_id, "sem_resposta", quem)["id"]
    texto = ENCAMINHADA if resultado.resposta == ENCAMINHAR else resultado.resposta
    return Resposta(resposta=texto, fontes=nomes_das_fontes(resultado.fontes),
                    respondida=resultado.respondida, precisa_login=resultado.precisa_login, chamado=chamado)


@protegidas.post("/avaliacao", status_code=204)
def avaliacao(dados: Avaliacao, quem: Visitante) -> None:
    atendimentos.avaliar(dados.evento_id, dados.util, quem)


@protegidas.post("/codigo", status_code=202)
def codigo(dados: Email) -> None:
    login.pedir_codigo(obter_config().banco, dados.email)


@protegidas.post("/entrar", status_code=204)
def entrar(dados: Entrada, request: Request, response: Response) -> None:
    banco = obter_config().banco
    passe = login.entrar(banco, dados.email, dados.codigo)
    if passe is None:
        raise HTTPException(401, "Código inválido ou vencido.")
    request.state.cliente_id = login.cliente_do_passe(banco, passe)
    if dados.eventos:
        atendimentos.assumir_conversa(dados.eventos, request.state.cliente_id)
    # HttpOnly: nem um script na página consegue ler o passe.
    response.set_cookie(COOKIE, passe, max_age=int(login.VALIDADE_PASSE.total_seconds()), path="/chat",
                        httponly=True, samesite="strict", secure=request.url.scheme == "https")


@protegidas.post("/sair", status_code=204)
def sair(response: Response, quem: Visitante, passe: Passe = None) -> None:
    if passe:
        login.sair(obter_config().banco, passe)
    response.delete_cookie(COOKIE, path="/chat", httponly=True, samesite="strict")


@protegidas.get("/estado")
def estado(quem: Visitante) -> Estado:
    """A página consulta de tempos em tempos para mostrar as respostas da equipe e as mudanças nos pedidos."""
    if quem is None:
        return Estado(entrou=False)
    return Estado(entrou=True, chamados=atendimentos.chamados_do_cliente(quem),
                  pedidos=pedidos.mudancas(obter_config().banco, quem))


@protegidas.post("/chamados/{chamado_id}/reabrir")
def reabrir(chamado_id: int, dados: Reabertura, quem: Cliente, tarefas: BackgroundTasks) -> ChamadoCliente:
    chamado = atendimentos.reabrir_chamado(chamado_id, dados.comentario, quem)
    tarefas.add_task(avisos.chamado_mudou, chamado)  # depois da resposta, para o cliente não esperar
    return ChamadoCliente.model_validate(chamado)


rotas.include_router(protegidas)
