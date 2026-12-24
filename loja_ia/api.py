"""API REST da demonstração. Execute: uvicorn loja_ia.api:app"""

import asyncio
import hmac
import logging
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated, Literal

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query, Request, Response, Security
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, ConfigDict, Field

from . import acessos, atendimentos, avisos, chat, login
from .assistente import Atendimento
from .atendimentos import agora
from .banco import conectar, preparar
from .busca import carregar_nota_minima, obter_buscador
from .config import obter_config
from .mascaramento import mascarar
from .modelos import obter_llm
from .monitoramento import resumo_uso
from .retencao import limpar_pela_config

log = logging.getLogger("loja_ia")
Evento = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[\w.:-]+$")]


class PedidoCodigo(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class PedidoLogin(PedidoCodigo):
    codigo: str = Field(pattern=r"^\d{6}$")


class Passe(BaseModel):
    passe: str
    validade_segundos: int


class PedidoAtendimento(BaseModel):
    """O cliente não é informado aqui: ele vem do passe obtido no login."""

    evento_id: Evento
    mensagem: str = Field(min_length=1, max_length=4000)


class RespostaAtendimento(Atendimento):
    evento_id: str


class NovoChamado(BaseModel):
    evento_id: Evento
    motivo: Literal["sem_resposta", "pedido_do_cliente"] = "sem_resposta"


class MensagemChamado(BaseModel):
    autor: Literal["equipe", "cliente", "edicao"]
    texto: str
    criado_em: str


class Chamado(BaseModel):
    id: int
    evento_id: str
    cliente_id: int | None  # vazio quando a pergunta foi feita sem login
    motivo: str
    status: str
    mensagem_mascarada: str | None  # a pergunta do cliente, com os dados pessoais trocados por marcadores
    criado_em: str
    resposta_equipe: str | None
    resolvido_em: str | None
    resposta_editada_em: str | None
    historico: list[MensagemChamado]  # respostas anteriores e comentários de quem reabriu
    edicoes: list[MensagemChamado]  # textos que a equipe trocou ao editar a resposta; o cliente não os vê


class ChamadoAberto(Chamado):
    novo: bool  # falso quando este evento já tinha um chamado


class ListaChamados(BaseModel):
    abertos: int
    resolvidos: int
    chamados: list[Chamado]


class Resolucao(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    resposta: str = Field(min_length=1, max_length=4000)


class Avaliacao(BaseModel):
    evento_id: Evento
    util: bool


class Previsao(BaseModel):
    data_prevista: str
    categoria: str
    previsto: float
    limite_inferior: float
    limite_superior: float
    modelo_versao: str


class Risco(BaseModel):
    cliente_id: int
    probabilidade: float
    alto_risco: bool
    data_calculo: str
    modelo_versao: str


def limpar_registros() -> None:
    try:
        limpar_pela_config()
    except Exception:  # a limpeza falhar não pode derrubar o atendimento
        log.exception("falha ao apagar registros antigos")


async def limpar_todo_dia() -> None:
    while True:
        await asyncio.sleep(24 * 60 * 60)
        await asyncio.to_thread(limpar_registros)


@asynccontextmanager
async def ciclo(app: FastAPI) -> AsyncIterator[None]:
    cfg = obter_config()
    preparar(cfg.banco)
    limpar_registros()
    # Configuração de modelo errada impede a API de abrir, em vez de falhar na primeira pergunta.
    carregar_nota_minima(cfg.embeddings_id)
    obter_llm()
    obter_buscador()
    mascarar("aquecimento")
    tarefa = asyncio.create_task(limpar_todo_dia())
    yield
    tarefa.cancel()
    with suppress(asyncio.CancelledError):
        await tarefa


app = FastAPI(title="Loja Aurora IA", version="1.0.0", lifespan=ciclo,
              description="Demonstração com dados fictícios: atendimento, previsão de vendas e risco de clientes."
                          " O chat dos clientes fica em [/chat](chat), e a tela da equipe, em [/equipe](equipe).")
app.include_router(chat.rotas)
PAGINA_EQUIPE = (Path(__file__).parent / "equipe.html").read_text(encoding="utf-8")


def autenticar(request: Request,
               chave: Annotated[str | None, Security(APIKeyHeader(
                   name="X-API-Key", scheme_name="Chave de acesso", auto_error=False))]) -> str:
    """Devolve a função da chave. Compara com todas, para o tempo de resposta não dar pistas."""
    papel = None
    for nome, esperada in obter_config().chaves_por_papel().items():
        if hmac.compare_digest((chave or "").encode(), esperada.encode()):
            papel = nome
    if papel is None:
        raise HTTPException(401, "Credencial inválida.")
    request.state.papel = papel
    return papel


def limitar(papel: Annotated[str, Depends(autenticar)]) -> str:
    acessos.limitar(papel, obter_config().limite_por_minuto)
    return papel


def somente(papel_exigido: str) -> list:
    """Libera a rota para uma função; a administração entra em todas."""
    def conferir(papel: Annotated[str, Depends(limitar)]) -> None:
        if papel not in (papel_exigido, "admin"):
            raise HTTPException(403, "Esta chave não dá acesso a esta função.")
    return [Depends(conferir)]


so_atendimento = somente("atendimento")
so_equipe = somente("equipe")  # usada pela tela da equipe
so_relatorios = somente("relatorios")
so_admin = somente("admin")

PasseCliente = Annotated[str | None, Security(APIKeyHeader(
    name="X-Cliente-Passe", scheme_name="Passe do cliente", auto_error=False,
    description="Opcional. Obtido em POST /login; necessário para consultar pedidos."))]


def cliente_logado(request: Request, passe: PasseCliente) -> int | None:
    """Um passe vencido vale como nenhum: o assistente pede um novo login quando for preciso."""
    request.state.cliente_id = login.cliente_do_passe(obter_config().banco, passe)
    return request.state.cliente_id


ClienteLogado = Annotated[int | None, Depends(cliente_logado)]


@app.middleware("http")
async def medir(request: Request, call_next) -> Response:
    inicio = time.perf_counter()
    status = 500
    try:
        resposta = await call_next(request)
        status = resposta.status_code
        return resposta
    finally:
        # Registra o molde da rota, sem parâmetros nem conteúdo da mensagem.
        rota = getattr(request.scope.get("route"), "path", "desconhecida")
        extra = getattr(request.state, "atendimento", None)
        papel = getattr(request.state, "papel", None)
        momento, banco = agora(), obter_config().banco
        if rota in ("/", "/equipe", "/chat", "/saude", "desconhecida"):
            pass
        elif papel is None or status == 429:
            acessos.contar_recusa(banco, momento, rota, status)
        else:
            acessos.registrar(banco, momento, papel, getattr(request.state, "cliente_id", None),
                              request.method, rota, status)
            with conectar(banco) as con:
                con.execute(
                    "INSERT INTO metricas (criado_em, rota, status, latencia_ms, modo, modelo, prompt_versao,"
                    " respondida, tokens) VALUES (?,?,?,?,?,?,?,?,?)",
                    (momento, rota, status, (time.perf_counter() - inicio) * 1000,
                     *((extra.modo, extra.modelo, extra.prompt_versao, extra.respondida, extra.tokens)
                       if extra else (None,) * 5)))


app.add_middleware(acessos.LimitarCorpo)


@app.get("/", include_in_schema=False)
def inicio() -> RedirectResponse:
    return RedirectResponse("docs")


@app.get("/saude")
def saude() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/login/codigo", dependencies=so_atendimento, status_code=202)
def pedir_codigo(pedido: PedidoCodigo) -> dict[str, str]:
    """Envia um código ao cliente. Na demonstração, ele aparece na janela da API."""
    login.pedir_codigo(obter_config().banco, pedido.email)
    return {"mensagem": "Se o e-mail estiver cadastrado, um código foi enviado. Ele vale por 10 minutos."}


@app.post("/login", dependencies=so_atendimento)
def entrar(pedido: PedidoLogin, request: Request) -> Passe:
    """Troca o código por um passe, enviado depois no cabeçalho X-Cliente-Passe."""
    cfg = obter_config()
    passe = login.entrar(cfg.banco, pedido.email, pedido.codigo)
    if passe is None:
        raise HTTPException(401, "Código inválido ou vencido.")
    request.state.cliente_id = login.cliente_do_passe(cfg.banco, passe)
    return Passe(passe=passe, validade_segundos=int(login.VALIDADE_PASSE.total_seconds()))


@app.post("/login/sair", dependencies=so_atendimento, status_code=204)
def sair(passe: PasseCliente, cliente_id: ClienteLogado) -> None:
    if passe:
        login.sair(obter_config().banco, passe)


@app.post("/atendimento", dependencies=so_atendimento)
def atendimento(pedido: PedidoAtendimento, request: Request, cliente_id: ClienteLogado) -> RespostaAtendimento:
    resultado, novo = atendimentos.atender(pedido.evento_id, pedido.mensagem, cliente_id)
    if novo:
        request.state.atendimento = resultado
    return RespostaAtendimento(evento_id=pedido.evento_id, **resultado.model_dump())


@app.post("/chamados", dependencies=so_atendimento, status_code=201)
def abrir_chamado(novo: NovoChamado, cliente_id: ClienteLogado) -> ChamadoAberto:
    """Abre um chamado para a equipe. Repetir o mesmo evento devolve o chamado já aberto."""
    return ChamadoAberto(**atendimentos.abrir_chamado(novo.evento_id, novo.motivo, cliente_id))


@app.get("/chamados", dependencies=so_equipe)
def listar_chamados(status: Literal["aberto", "resolvido"] = "aberto",
                    limite: Annotated[int, Query(ge=1, le=200)] = 100) -> ListaChamados:
    """Abertos do mais antigo para o mais novo; resolvidos do mais recente para o mais antigo."""
    return ListaChamados(**atendimentos.listar_chamados(status, limite))


@app.post("/chamados/{chamado_id}/resolver", dependencies=so_equipe)
def resolver_chamado(chamado_id: int, resolucao: Resolucao, tarefas: BackgroundTasks) -> Chamado:
    """Grava a resposta da equipe e encerra o chamado. O cliente que entrou com o e-mail a vê no chat."""
    chamado = atendimentos.resolver_chamado(chamado_id, resolucao.resposta)
    tarefas.add_task(avisos.chamado_mudou, chamado)
    return Chamado(**chamado)


@app.put("/chamados/{chamado_id}/resposta", dependencies=so_equipe)
def editar_resposta(chamado_id: int, resolucao: Resolucao, tarefas: BackgroundTasks) -> Chamado:
    """Corrige a resposta de um chamado resolvido, sem reabri-lo. O cliente passa a ver o texto novo no chat."""
    chamado = atendimentos.editar_resposta(chamado_id, resolucao.resposta)
    if chamado["editado"]:
        tarefas.add_task(avisos.resposta_editada, chamado)
    return Chamado(**chamado)


@app.get("/equipe", include_in_schema=False)
def tela_da_equipe() -> HTMLResponse:
    """A página não contém dados nem chave: ela pede a chave e consulta as rotas acima."""
    nonce = secrets.token_urlsafe(16)
    return HTMLResponse(PAGINA_EQUIPE.replace("__NONCE__", nonce), headers={
        "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}';"
                                   " connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})


@app.post("/avaliacoes", dependencies=so_atendimento, status_code=204)
def avaliar(avaliacao: Avaliacao, cliente_id: ClienteLogado) -> None:
    atendimentos.avaliar(avaliacao.evento_id, avaliacao.util, cliente_id)


def _tabela_pronta(con, nome: str) -> None:
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nome,)).fetchone():
        raise HTTPException(503, "Modelo ainda não treinado.")


@app.get("/previsoes/vendas", dependencies=so_relatorios)
def previsoes(categoria: Literal["Total", "Calçados", "Roupas", "Acessórios"] = "Total") -> list[Previsao]:
    with conectar(obter_config().banco) as con:
        _tabela_pronta(con, "previsoes_vendas")
        linhas = con.execute("SELECT * FROM previsoes_vendas WHERE tipo='futuro' AND categoria=? "
                             "ORDER BY data_prevista", (categoria,)).fetchall()
    return [Previsao(**dict(x)) for x in linhas]


@app.get("/clientes/{cliente_id}/risco", dependencies=so_relatorios)
def risco(cliente_id: int, request: Request) -> Risco:
    request.state.cliente_id = cliente_id  # o registro mostra qual cliente foi consultado
    with conectar(obter_config().banco) as con:
        _tabela_pronta(con, "risco_clientes")
        linha = con.execute("SELECT * FROM risco_clientes WHERE cliente_id=?", (cliente_id,)).fetchone()
    if not linha:
        raise HTTPException(404, "Cliente sem compras nos últimos 180 dias ou inexistente.")
    return Risco(**dict(linha))


@app.get("/modelos", dependencies=so_relatorios)
def modelos_ativos() -> dict[str, str]:
    cfg = obter_config()
    return {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt_versao": cfg.prompt_versao}


@app.get("/metricas", dependencies=so_relatorios)
def metricas() -> dict:
    return resumo_uso(obter_config().banco)


@app.get("/acessos", dependencies=so_admin)
def ver_acessos(limite: Annotated[int, Query(ge=1, le=500)] = 100) -> dict:
    """Quem acessou o quê e quando, do mais novo para o mais antigo. Sem conteúdo nem nomes."""
    return acessos.listar(obter_config().banco, limite)
