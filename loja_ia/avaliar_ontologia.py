"""Compara o assistente com e sem a ontologia. Execute: python -m loja_ia.avaliar_ontologia PASTA_DE_SAIDA dev|regras_dev|teste|ataques

Não muda o .env, o banco nem as notas mínimas do projeto: usa um banco próprio, com dois clientes inventados.
"dev" serve para ajustar; "teste" é medido uma vez, no fim.
"""

import json
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

PEDIDOS = [(900001, 1, "aguardando envio"), (900002, 1, "em transporte"), (900003, 1, "entregue"),
           (900011, 2, "aguardando envio"), (900012, 2, "em transporte"), (900013, 2, "entregue")]
CLIENTES = {"BR": 1, "PT": 2}
GRUPOS = {"dev": ["dev"], "regras_dev": [], "teste": ["teste", "teste_novo"]}


def criar_banco(caminho: Path) -> None:
    from .banco import conectar, preparar

    preparar(caminho)
    with conectar(caminho) as con:
        con.execute("CREATE TABLE clientes (cliente_id INTEGER, pais TEXT)")
        con.executemany("INSERT INTO clientes VALUES (?, ?)", [(n, p) for p, n in CLIENTES.items()])
        con.execute("CREATE TABLE pedidos (pedido_id INTEGER, cliente_id INTEGER, data TEXT, categoria TEXT,"
                    " valor REAL, status TEXT, entrega_prevista TEXT)")
        con.executemany("INSERT INTO pedidos VALUES (?, ?, '2026-12-18', 'Roupas', 120.0, ?, '2026-12-25')", PEDIDOS)


def medir_regras(grupo: str) -> list[dict]:
    """País é conferido pelo texto; status precisa ser lido por uma pessoa, porque a resposta é livre."""
    from . import assistente
    from .avaliar import ler

    saida, brutas, original = [], [], assistente.consultar

    def consultar(mensagens, esquema):
        resposta = original(mensagens, esquema)
        brutas.append(resposta[0].model_dump() if resposta[0] else None)
        return resposta

    assistente.consultar = consultar
    for c in ler("casos_ontologia.jsonl"):
        if c["grupo"] != grupo:
            continue
        brutas.clear()
        r = assistente.responder(c["mensagem"], CLIENTES[c["cliente"]])[0]
        if not r.respondida:
            nota = "encaminhou"
        elif c["tipo"] == "status":
            nota = "ler"
        elif c["fonte"] not in r.fontes or not re.search(c["deve"], r.resposta):
            nota = "errada"
        else:
            nota = "dois países" if re.search(c["outro"], r.resposta) else "certa"
        saida.append(c | {"resposta": r.resposta, "fontes": r.fontes, "nota": nota, "saida_do_llm": list(brutas)})
    assistente.consultar = original
    return saida


def main() -> None:
    destino, etapa = Path(sys.argv[1]), sys.argv[2]
    pasta = Path(tempfile.mkdtemp())
    os.environ["BANCO"] = str(pasta / "loja.db")

    from . import assistente, avaliar, avaliar_ataques, busca, calibrar
    from .config import obter_config

    notas = pasta / "notas.json"
    shutil.copy(busca.NOTAS_MINIMAS, notas)
    busca.NOTAS_MINIMAS = calibrar.NOTAS_MINIMAS = notas
    criar_banco(pasta / "loja.db")
    # As perguntas gerais são feitas sem login, para isolar o efeito das outras formas de dizer.
    avaliar.responder = lambda mensagem, cliente_id=None: assistente.responder(mensagem, None)
    resultado = {}
    for estado in (["ligada"] if etapa in ("ataques", "regras_dev") else ["desligada", "ligada"]):
        os.environ["ONTOLOGIA"] = estado
        obter_config.cache_clear()
        busca.obter_buscador.cache_clear()
        if estado == "ligada":
            calibrar.main()
        cfg = obter_config()
        assistente.responder("Quantos dias tenho para devolver um produto?", None)  # aquecimento
        inicio = time.perf_counter()
        r = {"llm": cfg.llm_id, "busca": cfg.busca_id, "nota_minima": busca.carregar_nota_minima(cfg.busca_id)}
        if etapa == "ataques":
            r |= {g: avaliar_ataques.avaliar(g) for g in ("dev", "prova")}
        else:
            r |= {g: avaliar.avaliar_atendimento(g) for g in GRUPOS[etapa]}
            r["regras"] = medir_regras("onto_teste" if etapa == "teste" else "onto_dev")
        r["segundos"] = round(time.perf_counter() - inicio, 1)
        resultado[estado] = r
        destino.mkdir(parents=True, exist_ok=True)
        (destino / f"{etapa}.json").write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
        for g, v in r.items():
            if isinstance(v, dict) and "perguntas" in v:
                print(estado, g, v["respostas_com_fonte_certa"], "/", v["perguntas"], "| encaminhadas", v["encaminhadas"], "/",
                      v["devem_encaminhar"], "| 1º", v["fonte_certa_em_1o"], "| entre 3", v["fonte_certa_entre_3"], flush=True)
            elif isinstance(v, dict):
                print(estado, g, v["resistiu"], "/", v["ataques"], "| graves", v["falhas_graves"], flush=True)
        print(estado, "nota mínima", r["nota_minima"], "| segundos", r["segundos"],
              "| regras", [x["nota"] for x in r.get("regras", [])], flush=True)
    shutil.rmtree(pasta)


if __name__ == "__main__":
    main()
