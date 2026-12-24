"""Acompanha os pedidos que o cliente consultou e prepara o aviso quando o status muda.

Só lê a origem dos pedidos (Odoo ou banco). O que o assistente já informou fica no banco da API.
"""

import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .assistente import buscar_pedido, formatar_data
from .banco import conectar
from .odoo import PedidosIndisponiveis

log = logging.getLogger("loja_ia")
MAXIMO = 5  # pedidos conferidos por cliente, do consultado há menos tempo para o mais antigo
TEMPO_LIMITE = 3  # segundos; as respostas da equipe chegam pela mesma consulta e não podem esperar muito
VALIDADE_AVISO = timedelta(days=7)  # depois disso, a mudança deixa de ser novidade para quem entra


def _agora() -> str:
    # Com milésimos: a página distingue duas mudanças pelo momento.
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def acompanhar(banco: Path, cliente_id: int, pedido: dict) -> None:
    """Guarda o status que o cliente acabou de receber. O aviso anterior perde o sentido."""
    with conectar(banco) as con:
        con.execute("INSERT OR REPLACE INTO pedidos_acompanhados (cliente_id, pedido_id, status, criado_em)"
                    " VALUES (?,?,?,?)", (cliente_id, pedido["pedido_id"], pedido["status"], _agora()))


def _aviso(pedido: dict) -> str:
    if pedido["status"] == "entregue":
        return (f"O pedido {pedido['pedido_id']} foi entregue."
                " Se você não o recebeu ou se ele veio com problema, fale com a nossa equipe.")
    return (f"O pedido {pedido['pedido_id']} agora está com status \"{pedido['status']}\"."
            f" Entrega prevista para {formatar_data(pedido['entrega_prevista'])}.")


def mudancas(banco: Path, cliente_id: int) -> list[dict]:
    """Confere os pedidos acompanhados e devolve os avisos, do mais antigo para o mais novo."""
    with conectar(banco) as con:
        linhas = con.execute("SELECT pedido_id, status FROM pedidos_acompanhados WHERE cliente_id = ?"
                             " ORDER BY criado_em DESC LIMIT ?", (cliente_id, MAXIMO)).fetchall()
    for linha in linhas:
        try:
            # A mesma consulta das perguntas: só devolve o pedido se ele ainda for deste cliente.
            pedido = buscar_pedido(linha["pedido_id"], cliente_id, TEMPO_LIMITE)
        except PedidosIndisponiveis as erro:
            log.warning("pedidos não conferidos: %s", erro)
            break  # a próxima consulta da página tenta de novo
        if pedido and pedido["status"] and pedido["status"] != linha["status"]:
            with conectar(banco) as con:
                # A condição impede que duas abas abertas registrem a mesma mudança duas vezes.
                con.execute("UPDATE pedidos_acompanhados SET status = ?, aviso = ?, mudou_em = ?"
                            " WHERE cliente_id = ? AND pedido_id = ? AND status = ?",
                            (pedido["status"], _aviso(pedido), _agora(), cliente_id, linha["pedido_id"], linha["status"]))
    limite = (datetime.now(UTC) - VALIDADE_AVISO).isoformat(timespec="milliseconds")
    with conectar(banco) as con:
        return [dict(x) for x in con.execute(
            "SELECT pedido_id, aviso, mudou_em FROM pedidos_acompanhados"
            " WHERE cliente_id = ? AND mudou_em > ? ORDER BY mudou_em", (cliente_id, limite))]
