"""API REST da demonstração. Execute: uvicorn loja_ia.api:app"""

import asyncio
import hmac
import logging
import secrets
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, Security
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, ConfigDict, Field

from . import acessos, login
from .assistente import Atendimento, responder, restaurar
from .banco import SEM_LOGIN, conectar, preparar
from .busca import carregar_nota_minima, obter_buscador
from .config import obter_config
from .mascaramento import mascarar
from .modelos import ModeloIndisponivel, obter_llm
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
                          " A tela da equipe fica em [/equipe](equipe).")
PAGINA_EQUIPE = (Path(__file__).parent / "equipe.html").read_text(encoding="utf-8")

_chamadas: dict[str, deque[float]] = defaultdict(deque)
_trava = Lock()


def agora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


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
    """Janela de um minuto na memória; com mais de um processo, use um armazenamento comum."""
    momento = time.monotonic()
    with _trava:
        fila = _chamadas[papel]
        while fila and momento - fila[0] > 60:
            fila.popleft()
        if len(fila) >= obter_config().limite_por_minuto:
            raise HTTPException(429, "Muitas requisições. Tente em instantes.", headers={"Retry-After": "60"})
        fila.append(momento)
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
        if rota in ("/", "/equipe", "/saude", "desconhecida"):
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
    cfg = obter_config()
    dono = cliente_id or SEM_LOGIN
    # HMAC em vez de hash simples: o conteúdo não pode ser adivinhado a partir do banco.
    impressao = login.impressao("atendimento", f"{dono}|{pedido.mensagem}")
    with conectar(cfg.banco) as con:
        salvo = con.execute("SELECT * FROM atendimentos WHERE evento_id = ?", (pedido.evento_id,)).fetchone()
    if salvo:
        if salvo["pedido_hash"] != impressao:
            raise HTTPException(409, "Este evento_id já foi usado com outro conteúdo.")
        resultado, mapa = Atendimento.model_validate_json(salvo["resposta_json"]), mascarar(pedido.mensagem)[1]
    else:
        try:
            resultado, mapa = responder(pedido.mensagem, cliente_id)
        except ModeloIndisponivel as erro:
            log.warning("falha no LLM: %s", erro)
            raise HTTPException(503, "Serviço temporariamente indisponível.") from erro
        with conectar(cfg.banco) as con:
            # A pergunta só é guardada quando a equipe vai precisar dela, e sempre mascarada.
            pergunta = mascarar(pedido.mensagem)[0] if resultado.precisa_humano else None
            con.execute("INSERT OR IGNORE INTO atendimentos (evento_id, criado_em, cliente_id, pedido_hash,"
                        " resposta_json, mensagem_mascarada) VALUES (?,?,?,?,?,?)",
                        (pedido.evento_id, agora(), dono, impressao, resultado.model_dump_json(), pergunta))
        request.state.atendimento = resultado
    return RespostaAtendimento(evento_id=pedido.evento_id, **restaurar(resultado, mapa).model_dump())


def dados_do_chamado(linha) -> dict:
    return dict(linha) | {"cliente_id": linha["cliente_id"] or None}


@app.post("/chamados", dependencies=so_atendimento, status_code=201)
def abrir_chamado(novo: NovoChamado, cliente_id: ClienteLogado) -> ChamadoAberto:
    """Abre um chamado para a equipe. Repetir o mesmo evento devolve o chamado já aberto."""
    with conectar(obter_config().banco) as con:
        dono = con.execute("SELECT cliente_id, mensagem_mascarada FROM atendimentos"
                           " WHERE evento_id = ? AND cliente_id = ?",
                           (novo.evento_id, cliente_id or SEM_LOGIN)).fetchone()
        if not dono:
            raise HTTPException(404, "Atendimento não encontrado.")
        inserido = con.execute(
            # O filtro evita gastar números de chamado em repetições; o OR IGNORE cobre envios simultâneos.
            "INSERT OR IGNORE INTO chamados (evento_id, cliente_id, motivo, criado_em, mensagem_mascarada)"
            " SELECT ?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM chamados WHERE evento_id = ?)",
            (novo.evento_id, dono["cliente_id"], novo.motivo, agora(), dono["mensagem_mascarada"],
             novo.evento_id)).rowcount == 1
        linha = con.execute("SELECT * FROM chamados WHERE evento_id = ?", (novo.evento_id,)).fetchone()
    return ChamadoAberto(**dados_do_chamado(linha), novo=inserido)


@app.get("/chamados", dependencies=so_equipe)
def listar_chamados(status: Literal["aberto", "resolvido"] = "aberto",
                    limite: Annotated[int, Query(ge=1, le=200)] = 100) -> ListaChamados:
    """Abertos do mais antigo para o mais novo; resolvidos do mais recente para o mais antigo."""
    ordem = "id" if status == "aberto" else "resolvido_em DESC, id DESC"
    with conectar(obter_config().banco) as con:
        totais = dict(con.execute("SELECT status, COUNT(*) FROM chamados GROUP BY status").fetchall())
        linhas = con.execute(f"SELECT * FROM chamados WHERE status = ? ORDER BY {ordem} LIMIT ?",
                             (status, limite)).fetchall()
    return ListaChamados(abertos=totais.get("aberto", 0), resolvidos=totais.get("resolvido", 0),
                         chamados=[Chamado(**dados_do_chamado(linha)) for linha in linhas])


@app.post("/chamados/{chamado_id}/resolver", dependencies=so_equipe)
def resolver_chamado(chamado_id: int, resolucao: Resolucao) -> Chamado:
    """Grava a resposta da equipe e encerra o chamado. A demonstração não envia a resposta ao cliente."""
    with conectar(obter_config().banco) as con:
        # A condição no UPDATE impede que duas pessoas resolvam o mesmo chamado.
        mudou = con.execute("UPDATE chamados SET status = 'resolvido', resposta_equipe = ?, resolvido_em = ?"
                            " WHERE id = ? AND status = 'aberto'",
                            (resolucao.resposta, agora(), chamado_id)).rowcount == 1
        linha = con.execute("SELECT * FROM chamados WHERE id = ?", (chamado_id,)).fetchone()
    if not linha:
        raise HTTPException(404, "Chamado não encontrado.")
    if not mudou:
        raise HTTPException(409, "Este chamado já foi resolvido.")
    return Chamado(**dados_do_chamado(linha))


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
    with conectar(obter_config().banco) as con:
        if not con.execute("SELECT 1 FROM atendimentos WHERE evento_id = ? AND cliente_id = ?",
                           (avaliacao.evento_id, cliente_id or SEM_LOGIN)).fetchone():
            raise HTTPException(404, "Atendimento não encontrado.")
        con.execute("INSERT OR REPLACE INTO avaliacoes_usuario VALUES (?,?,?)",
                    (avaliacao.evento_id, avaliacao.util, agora()))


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
