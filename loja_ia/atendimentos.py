"""Atendimentos e chamados no banco. Usado pela API e pelo chat dos clientes."""

import logging
from datetime import UTC, datetime

from fastapi import HTTPException

from . import login, pedidos
from .assistente import Atendimento, responder, restaurar
from .banco import SEM_LOGIN, conectar
from .config import obter_config
from .mascaramento import mascarar
from .modelos import ModeloIndisponivel

log = logging.getLogger("loja_ia")
EDICAO = "edicao"  # autor, em chamado_mensagens, do texto que uma edição da equipe substituiu


def agora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def atender(evento_id: str, mensagem: str, cliente_id: int | None) -> tuple[Atendimento, bool]:
    """Devolve a resposta e se ela é nova. Repetir o evento devolve a resposta já guardada."""
    cfg = obter_config()
    dono = cliente_id or SEM_LOGIN
    # HMAC em vez de hash simples: o conteúdo não pode ser adivinhado a partir do banco.
    impressao = login.impressao("atendimento", f"{dono}|{mensagem}")
    with conectar(cfg.banco) as con:
        salvo = con.execute("SELECT * FROM atendimentos WHERE evento_id = ?", (evento_id,)).fetchone()
    if salvo:
        if salvo["pedido_hash"] != impressao:
            raise HTTPException(409, "Este evento_id já foi usado com outro conteúdo.")
        return restaurar(Atendimento.model_validate_json(salvo["resposta_json"]), mascarar(mensagem)[1]), False
    try:
        resultado, mapa = responder(mensagem, cliente_id)
    except ModeloIndisponivel as erro:
        log.warning("falha no LLM: %s", erro)
        raise HTTPException(503, "Serviço temporariamente indisponível.") from erro
    # A pergunta só é guardada quando a equipe vai precisar dela, e sempre mascarada.
    pergunta = mascarar(mensagem)[0] if resultado.precisa_humano else None
    with conectar(cfg.banco) as con:
        con.execute("INSERT OR IGNORE INTO atendimentos (evento_id, criado_em, cliente_id, pedido_hash,"
                    " resposta_json, mensagem_mascarada) VALUES (?,?,?,?,?,?)",
                    (evento_id, agora(), dono, impressao, resultado.model_dump_json(), pergunta))
    if resultado.pedido and cliente_id:
        pedidos.acompanhar(cfg.banco, cliente_id, resultado.pedido)
    return restaurar(resultado, mapa), True


def avaliar(evento_id: str, util: bool, cliente_id: int | None) -> None:
    with conectar(obter_config().banco) as con:
        if not con.execute("SELECT 1 FROM atendimentos WHERE evento_id = ? AND cliente_id = ?",
                           (evento_id, cliente_id or SEM_LOGIN)).fetchone():
            raise HTTPException(404, "Atendimento não encontrado.")
        con.execute("INSERT OR REPLACE INTO avaliacoes_usuario VALUES (?,?,?)", (evento_id, util, agora()))


def _dados(con, linha) -> dict:
    falas = [dict(x) for x in con.execute(
        "SELECT autor, texto, criado_em FROM chamado_mensagens WHERE chamado_id = ? ORDER BY id", (linha["id"],))]
    # Os textos trocados numa edição ficam à parte: só a equipe os vê, nunca o cliente nem o e-mail.
    return dict(linha) | {"cliente_id": linha["cliente_id"] or None,
                          "historico": [f for f in falas if f["autor"] != EDICAO],
                          "edicoes": [f for f in falas if f["autor"] == EDICAO]}


def abrir_chamado(evento_id: str, motivo: str, cliente_id: int | None) -> dict:
    """Repetir o mesmo evento devolve o chamado já aberto."""
    with conectar(obter_config().banco) as con:
        dono = con.execute("SELECT cliente_id, mensagem_mascarada FROM atendimentos"
                           " WHERE evento_id = ? AND cliente_id = ?",
                           (evento_id, cliente_id or SEM_LOGIN)).fetchone()
        if not dono:
            raise HTTPException(404, "Atendimento não encontrado.")
        inserido = con.execute(
            # O filtro evita gastar números de chamado em repetições; o OR IGNORE cobre envios simultâneos.
            "INSERT OR IGNORE INTO chamados (evento_id, cliente_id, motivo, criado_em, mensagem_mascarada)"
            " SELECT ?,?,?,?,? WHERE NOT EXISTS (SELECT 1 FROM chamados WHERE evento_id = ?)",
            (evento_id, dono["cliente_id"], motivo, agora(), dono["mensagem_mascarada"], evento_id)).rowcount == 1
        linha = con.execute("SELECT * FROM chamados WHERE evento_id = ?", (evento_id,)).fetchone()
        return _dados(con, linha) | {"novo": inserido}


def listar_chamados(status: str, limite: int) -> dict:
    ordem = "id" if status == "aberto" else "resolvido_em DESC, id DESC"
    with conectar(obter_config().banco) as con:
        totais = dict(con.execute("SELECT status, COUNT(*) FROM chamados GROUP BY status").fetchall())
        linhas = con.execute(f"SELECT * FROM chamados WHERE status = ? ORDER BY {ordem} LIMIT ?",
                             (status, limite)).fetchall()
        return {"abertos": totais.get("aberto", 0), "resolvidos": totais.get("resolvido", 0),
                "chamados": [_dados(con, x) for x in linhas]}


def chamados_do_cliente(cliente_id: int, limite: int = 20) -> list[dict]:
    """Os mais recentes, do mais antigo para o mais novo."""
    with conectar(obter_config().banco) as con:
        linhas = con.execute("SELECT * FROM chamados WHERE cliente_id = ? ORDER BY id DESC LIMIT ?",
                             (cliente_id, limite)).fetchall()
        return [_dados(con, x) for x in reversed(linhas)]


def resolver_chamado(chamado_id: int, resposta: str) -> dict:
    with conectar(obter_config().banco) as con:
        # A condição no UPDATE impede que duas pessoas resolvam o mesmo chamado.
        mudou = con.execute("UPDATE chamados SET status = 'resolvido', resposta_equipe = ?, resolvido_em = ?"
                            " WHERE id = ? AND status = 'aberto'", (resposta, agora(), chamado_id)).rowcount == 1
        linha = con.execute("SELECT * FROM chamados WHERE id = ?", (chamado_id,)).fetchone()
        if not linha:
            raise HTTPException(404, "Chamado não encontrado.")
        if not mudou:
            raise HTTPException(409, "Este chamado já foi resolvido.")
        return _dados(con, linha)


def editar_resposta(chamado_id: int, resposta: str) -> dict:
    """Troca a resposta de um chamado resolvido, que continua resolvido. O texto anterior fica guardado.

    Salvar o mesmo texto não conta como edição."""
    with conectar(obter_config().banco) as con:
        con.execute("BEGIN IMMEDIATE")  # o cliente pode reabrir o chamado ao mesmo tempo
        linha = con.execute("SELECT * FROM chamados WHERE id = ?", (chamado_id,)).fetchone()
        if not linha:
            raise HTTPException(404, "Chamado não encontrado.")
        if linha["status"] != "resolvido":
            raise HTTPException(409, "Este chamado está aberto. Responda a ele em vez de editar.")
        editado = resposta != linha["resposta_equipe"]
        if editado:
            con.execute("INSERT INTO chamado_mensagens (chamado_id, autor, texto, criado_em) VALUES (?,?,?,?)",
                        (chamado_id, EDICAO, linha["resposta_equipe"] or "",
                         linha["resposta_editada_em"] or linha["resolvido_em"] or agora()))
            con.execute("UPDATE chamados SET resposta_equipe = ?, resposta_editada_em = ? WHERE id = ?",
                        (resposta, agora(), chamado_id))
        linha = con.execute("SELECT * FROM chamados WHERE id = ?", (chamado_id,)).fetchone()
        return _dados(con, linha) | {"editado": editado}


def reabrir_chamado(chamado_id: int, comentario: str, cliente_id: int) -> dict:
    """Só o dono reabre. A resposta anterior vai para o histórico, junto com o comentário mascarado."""
    comentario = mascarar(comentario)[0]
    with conectar(obter_config().banco) as con:
        con.execute("BEGIN IMMEDIATE")  # dois envios ao mesmo tempo não duplicam o histórico
        linha = con.execute("SELECT * FROM chamados WHERE id = ? AND cliente_id = ?",
                            (chamado_id, cliente_id)).fetchone()
        if not linha:
            raise HTTPException(404, "Chamado não encontrado.")
        if linha["status"] != "resolvido":
            raise HTTPException(409, "Este chamado já está aberto.")
        con.executemany("INSERT INTO chamado_mensagens (chamado_id, autor, texto, criado_em) VALUES (?,?,?,?)",
                        [(chamado_id, "equipe", linha["resposta_equipe"] or "",
                          linha["resposta_editada_em"] or linha["resolvido_em"] or agora()),
                         (chamado_id, "cliente", comentario, agora())])
        con.execute("UPDATE chamados SET status = 'aberto', resposta_equipe = NULL, resolvido_em = NULL,"
                    " resposta_editada_em = NULL WHERE id = ?", (chamado_id,))
        return _dados(con, con.execute("SELECT * FROM chamados WHERE id = ?", (chamado_id,)).fetchone())


def assumir_conversa(eventos: list[str], cliente_id: int) -> None:
    """Liga ao cliente o que ele perguntou antes de entrar. Só quem fez a conversa conhece os códigos."""
    marcas = ",".join("?" * len(eventos))
    with conectar(obter_config().banco) as con:
        for tabela in ("atendimentos", "chamados"):
            con.execute(f"UPDATE {tabela} SET cliente_id = ? WHERE cliente_id = ? AND evento_id IN ({marcas})",
                        (cliente_id, SEM_LOGIN, *eventos))
