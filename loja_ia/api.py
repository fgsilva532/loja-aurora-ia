"""API REST da demonstração. Execute: uvicorn loja_ia.api:app"""

import hashlib
import hmac
import logging
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from threading import Lock
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response, Security
from fastapi.responses import RedirectResponse
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, Field

from .assistente import Atendimento, responder, restaurar
from .banco import conectar, preparar
from .busca import carregar_nota_minima, obter_buscador
from .config import obter_config
from .mascaramento import mascarar
from .modelos import ModeloIndisponivel, obter_llm
from .monitoramento import resumo_uso

log = logging.getLogger("loja_ia")
Evento = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[\w.:-]+$")]


class PedidoAtendimento(BaseModel):
    evento_id: Evento
    cliente_id: int = Field(gt=0)
    mensagem: str = Field(min_length=1, max_length=4000)


class RespostaAtendimento(Atendimento):
    evento_id: str


class NovoChamado(BaseModel):
    evento_id: Evento
    motivo: Literal["sem_resposta", "pedido_do_cliente"] = "sem_resposta"


class Chamado(BaseModel):
    id: int
    evento_id: str
    cliente_id: int
    motivo: str
    status: str
    mensagem_mascarada: str | None  # a pergunta do cliente, com os dados pessoais trocados por marcadores
    novo: bool  # falso quando o chamado deste evento já estava aberto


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


@asynccontextmanager
async def ciclo(app: FastAPI) -> AsyncIterator[None]:
    cfg = obter_config()
    preparar(cfg.banco)
    # Configuração de modelo errada impede a API de abrir, em vez de falhar na primeira pergunta.
    carregar_nota_minima(cfg.embeddings_id)
    obter_llm()
    obter_buscador()
    mascarar("aquecimento")
    yield


app = FastAPI(title="Loja Aurora IA", version="1.0.0", lifespan=ciclo,
              description="Demonstração com dados fictícios: atendimento, previsão de vendas e risco de clientes.")

_chamadas: dict[str, deque[float]] = defaultdict(deque)
_trava = Lock()


def agora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def autenticar(chave: Annotated[str | None, Security(APIKeyHeader(name="X-API-Key", auto_error=False))]) -> str:
    esperada = obter_config().service_api_key.get_secret_value()
    if not chave or not hmac.compare_digest(chave.encode(), esperada.encode()):
        raise HTTPException(401, "Credencial inválida.")
    return hashlib.sha256(chave.encode()).hexdigest()


def limitar(quem: Annotated[str, Depends(autenticar)]) -> None:
    """Janela de um minuto na memória; com mais de um processo, use um armazenamento comum."""
    momento = time.monotonic()
    with _trava:
        fila = _chamadas[quem]
        while fila and momento - fila[0] > 60:
            fila.popleft()
        if len(fila) >= obter_config().limite_por_minuto:
            raise HTTPException(429, "Muitas requisições. Tente em instantes.", headers={"Retry-After": "60"})
        fila.append(momento)


protegida = [Depends(limitar)]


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
        if rota not in ("/", "/saude", "desconhecida"):
            with conectar(obter_config().banco) as con:
                con.execute(
                    "INSERT INTO metricas (criado_em, rota, status, latencia_ms, modo, modelo, prompt_versao,"
                    " respondida, tokens) VALUES (?,?,?,?,?,?,?,?,?)",
                    (agora(), rota, status, (time.perf_counter() - inicio) * 1000,
                     *((extra.modo, extra.modelo, extra.prompt_versao, extra.respondida, extra.tokens)
                       if extra else (None,) * 5)))


@app.get("/", include_in_schema=False)
def inicio() -> RedirectResponse:
    return RedirectResponse("docs")


@app.get("/saude")
def saude() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/atendimento", dependencies=protegida)
def atendimento(pedido: PedidoAtendimento, request: Request) -> RespostaAtendimento:
    cfg = obter_config()
    # HMAC em vez de hash simples: o conteúdo não pode ser adivinhado a partir do banco.
    impressao = hmac.new(cfg.service_api_key.get_secret_value().encode(),
                         f"{pedido.cliente_id}|{pedido.mensagem}".encode(), hashlib.sha256).hexdigest()
    with conectar(cfg.banco) as con:
        salvo = con.execute("SELECT * FROM atendimentos WHERE evento_id = ?", (pedido.evento_id,)).fetchone()
    if salvo:
        if salvo["pedido_hash"] != impressao:
            raise HTTPException(409, "Este evento_id já foi usado com outro conteúdo.")
        resultado, mapa = Atendimento.model_validate_json(salvo["resposta_json"]), mascarar(pedido.mensagem)[1]
    else:
        try:
            resultado, mapa = responder(pedido.mensagem, pedido.cliente_id)
        except ModeloIndisponivel as erro:
            log.warning("falha no LLM: %s", erro)
            raise HTTPException(503, "Serviço temporariamente indisponível.") from erro
        with conectar(cfg.banco) as con:
            # A pergunta só é guardada quando a equipe vai precisar dela, e sempre mascarada.
            pergunta = mascarar(pedido.mensagem)[0] if resultado.precisa_humano else None
            con.execute("INSERT OR IGNORE INTO atendimentos (evento_id, criado_em, cliente_id, pedido_hash,"
                        " resposta_json, mensagem_mascarada) VALUES (?,?,?,?,?,?)",
                        (pedido.evento_id, agora(), pedido.cliente_id, impressao, resultado.model_dump_json(), pergunta))
        request.state.atendimento = resultado
    return RespostaAtendimento(evento_id=pedido.evento_id, **restaurar(resultado, mapa).model_dump())


@app.post("/chamados", dependencies=protegida, status_code=201)
def abrir_chamado(novo: NovoChamado) -> Chamado:
    """Abre um chamado para a equipe. Repetir o mesmo evento devolve o chamado já aberto."""
    with conectar(obter_config().banco) as con:
        dono = con.execute("SELECT cliente_id, mensagem_mascarada FROM atendimentos WHERE evento_id = ?",
                           (novo.evento_id,)).fetchone()
        if not dono:
            raise HTTPException(404, "Atendimento não encontrado.")
        inserido = con.execute(
            # O filtro evita gastar números de chamado em repetições; o OR IGNORE cobre envios simultâneos.
            "INSERT OR IGNORE INTO chamados (evento_id, cliente_id, motivo, criado_em, mensagem_mascarada)"
            " SELECT ?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM chamados WHERE evento_id = ?)",
            (novo.evento_id, dono["cliente_id"], novo.motivo, agora(), dono["mensagem_mascarada"],
             novo.evento_id)).rowcount == 1
        linha = con.execute("SELECT * FROM chamados WHERE evento_id = ?", (novo.evento_id,)).fetchone()
    return Chamado(**dict(linha), novo=inserido)


@app.post("/avaliacoes", dependencies=protegida, status_code=204)
def avaliar(avaliacao: Avaliacao) -> None:
    with conectar(obter_config().banco) as con:
        if not con.execute("SELECT 1 FROM atendimentos WHERE evento_id = ?", (avaliacao.evento_id,)).fetchone():
            raise HTTPException(404, "Atendimento não encontrado.")
        con.execute("INSERT OR REPLACE INTO avaliacoes_usuario VALUES (?,?,?)",
                    (avaliacao.evento_id, avaliacao.util, agora()))


def _tabela_pronta(con, nome: str) -> None:
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nome,)).fetchone():
        raise HTTPException(503, "Modelo ainda não treinado.")


@app.get("/previsoes/vendas", dependencies=protegida)
def previsoes(categoria: Literal["Total", "Calçados", "Roupas", "Acessórios"] = "Total") -> list[Previsao]:
    with conectar(obter_config().banco) as con:
        _tabela_pronta(con, "previsoes_vendas")
        linhas = con.execute("SELECT * FROM previsoes_vendas WHERE tipo='futuro' AND categoria=? "
                             "ORDER BY data_prevista", (categoria,)).fetchall()
    return [Previsao(**dict(x)) for x in linhas]


@app.get("/clientes/{cliente_id}/risco", dependencies=protegida)
def risco(cliente_id: int) -> Risco:
    with conectar(obter_config().banco) as con:
        _tabela_pronta(con, "risco_clientes")
        linha = con.execute("SELECT * FROM risco_clientes WHERE cliente_id=?", (cliente_id,)).fetchone()
    if not linha:
        raise HTTPException(404, "Cliente sem compras nos últimos 180 dias ou inexistente.")
    return Risco(**dict(linha))


@app.get("/modelos", dependencies=protegida)
def modelos_ativos() -> dict[str, str]:
    cfg = obter_config()
    return {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt_versao": cfg.prompt_versao}


@app.get("/metricas", dependencies=protegida)
def metricas() -> dict:
    return resumo_uso(obter_config().banco)
