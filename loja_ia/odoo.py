"""Consulta de pedidos no Odoo, pela API JSON-2, só para leitura. Usada com PEDIDOS_ORIGEM=odoo.

Também apoia odoo/instalar.sh:
    python -m loja_ia.odoo exportar <pasta>     grava os clientes e pedidos em CSV
    python -m loja_ia.odoo guardar-chave        lê a chave da entrada e a guarda no .env
"""

import csv
import sys
from pathlib import Path

import httpx

from .banco import conectar
from .chaves import gravar
from .config import obter_config

CAMPOS = ["numero", "cliente", "data", "categoria", "valor", "status", "entrega_prevista"]


class PedidosIndisponiveis(RuntimeError):
    """O Odoo não respondeu ou recusou a consulta."""


def buscar_pedido(pedido_id: int, cliente_id: int, tempo_limite: float = 10) -> dict | None:
    """Só devolve o pedido se ele pertencer ao cliente: os dois números vão no filtro."""
    cfg = obter_config()
    try:
        resposta = httpx.post(f"{cfg.odoo_url.rstrip('/')}/json/2/loja.pedido/search_read", timeout=tempo_limite,
                              headers={"Authorization": f"bearer {cfg.odoo_api_key.get_secret_value()}"},
                              json={"domain": [["numero", "=", str(pedido_id)], ["cliente", "=", str(cliente_id)]],
                                    "fields": CAMPOS, "limit": 1})
        resposta.raise_for_status()
        linhas = resposta.json()
        if not linhas:
            return None
        p = linhas[0]
        # Conferência extra: um filtro ignorado não pode mostrar o pedido de outra pessoa.
        if (p["numero"], p["cliente"]) != (str(pedido_id), str(cliente_id)):
            raise ValueError("o Odoo devolveu outro pedido")
        return {"pedido_id": pedido_id} | {c: p[c] for c in CAMPOS[2:]}
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError) as erro:
        # Só o tipo do erro: a mensagem poderia levar dados do pedido para o registro.
        codigo = f" {erro.response.status_code}" if isinstance(erro, httpx.HTTPStatusError) else ""
        raise PedidosIndisponiveis(f"{type(erro).__name__}{codigo}") from erro


def exportar(pasta: Path) -> None:
    consultas = {"clientes": "SELECT cliente_id, nome, pais, email FROM clientes",
                 "pedidos": "SELECT pedido_id, cliente_id, data, categoria, valor, status, entrega_prevista FROM pedidos"}
    with conectar(obter_config().banco) as con:
        for nome, consulta in consultas.items():
            cursor = con.execute(consulta)
            with open(pasta / f"{nome}.csv", "w", encoding="utf-8", newline="") as arquivo:
                escritor = csv.writer(arquivo)
                escritor.writerow(c[0] for c in cursor.description)
                escritor.writerows(cursor)


def main() -> None:
    if sys.argv[1] == "exportar":
        exportar(Path(sys.argv[2]))
    elif sys.argv[1] == "guardar-chave":
        gravar("ODOO_API_KEY", sys.stdin.read().strip())
        print("Chave do Odoo guardada no .env.")


if __name__ == "__main__":
    main()
