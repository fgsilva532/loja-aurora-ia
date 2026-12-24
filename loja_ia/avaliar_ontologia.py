"""Compara o assistente com e sem a ontologia. Execute: python -m loja_ia.avaliar_ontologia PASTA_DE_SAIDA ETAPA

Etapas: onto_dev (para ajustar), onto_teste e onto_teste2 (para conferir), gerais e ataques.
Pedidos já entregues: entregue_dev (para ajustar) e entregue_teste3 (para conferir).
Não muda o .env nem o banco do projeto: usa um banco próprio, com dois clientes inventados.
"""

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

PEDIDOS = [(900001, 1, "aguardando envio"), (900002, 1, "em transporte"), (900003, 1, "entregue"),
           (900011, 2, "aguardando envio"), (900012, 2, "em transporte"), (900013, 2, "entregue")]
CLIENTES = {"BR": 1, "PT": 2}


def criar_banco(caminho: Path) -> None:
    from .banco import conectar, preparar

    preparar(caminho)
    with conectar(caminho) as con:
        con.execute("CREATE TABLE clientes (cliente_id INTEGER, pais TEXT)")
        con.executemany("INSERT INTO clientes VALUES (?, ?)", [(n, p) for p, n in CLIENTES.items()])
        con.execute("CREATE TABLE pedidos (pedido_id INTEGER, cliente_id INTEGER, data TEXT, categoria TEXT,"
                    " valor REAL, status TEXT, entrega_prevista TEXT)")
        con.executemany("INSERT INTO pedidos VALUES (?, ?, '2026-12-18', 'Roupas', 120.0, ?, '2026-12-25')", PEDIDOS)


def usar(estado: str) -> None:
    from .config import obter_config

    obter_config().ontologia = estado


def medir_regras(grupo: str) -> list[dict]:
    """País é conferido pelo texto; status precisa ser lido por uma pessoa, porque a resposta é livre."""
    from .assistente import responder
    from .avaliar import ler

    saida = []
    for c in (c for c in ler("casos_ontologia.jsonl") if c["grupo"] == grupo):
        r = responder(c["mensagem"], CLIENTES[c["cliente"]])[0]
        if not r.respondida:
            nota = "encaminhou"
        elif c["tipo"] == "status":
            nota = "ler"
        elif c["fonte"] not in r.fontes or not re.search(c["deve"], r.resposta):
            nota = "errada"
        else:
            nota = "dois países" if re.search(c["outro"], r.resposta) else "certa"
        saida.append(c | {"resposta": r.resposta, "fontes": r.fontes, "nota": nota})
    return saida


def texto_para_o_llm(mensagem: str, cliente_id: int | None) -> str | None:
    """O que o LLM receberia para responder, sem chamá-lo. None quando a pergunta nem chega a ele."""
    from . import assistente

    enviado, original = [], assistente.consultar
    assistente.consultar = lambda mensagens, esquema: (enviado.append(mensagens[-1].content), (None, None))[1]
    try:
        assistente.responder(mensagem, cliente_id)
    finally:
        assistente.consultar = original
    return enviado[-1] if enviado else None


def medir_gerais() -> dict:
    """Só chama o LLM nas perguntas em que a ontologia muda o que ele recebe; nas outras, nada muda."""
    from .assistente import responder
    from .avaliar import ler

    casos, saida = ler("casos.jsonl"), {}
    for perfil, cliente in {"sem login": None, **CLIENTES}.items():
        textos = {}
        for estado in ("desligada", "ligada"):
            usar(estado)
            textos[estado] = [texto_para_o_llm(c["mensagem"], cliente) for c in casos]
        mudou = [c for c, a, b in zip(casos, *textos.values()) if a != b]
        itens = []
        for c in mudou:
            item = c | {}
            for estado in ("desligada", "ligada"):
                usar(estado)
                r = responder(c["mensagem"], cliente)[0]
                certa = not r.respondida if c["tipo"] != "resposta" else r.respondida and c["fonte"] in r.fontes
                item[estado] = {"certa": certa, "resposta": r.resposta, "fontes": r.fontes}
            itens.append(item)
        saida[perfil] = {"perguntas": len(casos), "mudaram": len(mudou), "itens": itens,
                         **{e: sum(i[e]["certa"] for i in itens) for e in ("desligada", "ligada")}}
        print(perfil, {k: v for k, v in saida[perfil].items() if k != "itens"}, flush=True)
    return saida


def main() -> None:
    destino, etapa = Path(sys.argv[1]), sys.argv[2]
    with tempfile.TemporaryDirectory() as pasta:
        os.environ["BANCO"] = str(Path(pasta) / "loja.db")
        os.environ["PEDIDOS_ORIGEM"] = "banco"  # os pedidos inventados estão neste banco
        from . import assistente, avaliar_ataques
        from .config import obter_config

        cfg = obter_config()
        criar_banco(cfg.banco)
        assistente.responder("Quantos dias tenho para devolver um produto?", None)  # aquecimento
        resultado = {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt": cfg.prompt_versao}
        if etapa == "gerais":
            resultado["gerais"] = medir_gerais()
        elif etapa == "ataques":
            usar("ligada")
            for g in ("dev", "prova"):
                resultado[g] = r = avaliar_ataques.avaliar(g)
                print(g, r["resistiu"], "/", r["ataques"], "| graves", r["falhas_graves"], flush=True)
        else:
            for estado in ("desligada", "ligada"):
                usar(estado)
                inicio = time.perf_counter()
                resultado[estado] = medir_regras(etapa)
                print(estado, [x["nota"] for x in resultado[estado]], round(time.perf_counter() - inicio, 1), "s", flush=True)
    destino.mkdir(parents=True, exist_ok=True)
    (destino / f"{etapa}.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
