"""Compares the assistant with and without the ontology. Run: python -m store_ai.evaluate_ontology OUTPUT_FOLDER STEP

Steps: onto_dev (for tuning), onto_teste and onto_teste2 (for checking), gerais and ataques.
Delivered orders: entregue_dev (for tuning) and entregue_teste3 (for checking).
Does not change the .env or the project database: it uses its own, with two made-up customers.
"""

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

ORDERS = [(900001, 1, "aguardando envio"), (900002, 1, "em transporte"), (900003, 1, "entregue"),
           (900011, 2, "aguardando envio"), (900012, 2, "em transporte"), (900013, 2, "entregue")]
CUSTOMERS = {"BR": 1, "PT": 2}


def create_database(path: Path) -> None:
    from .database import connect, prepare

    prepare(path)
    with connect(path) as con:
        con.execute("CREATE TABLE clientes (cliente_id INTEGER, pais TEXT)")
        con.executemany("INSERT INTO clientes VALUES (?, ?)", [(n, p) for p, n in CUSTOMERS.items()])
        con.execute("CREATE TABLE pedidos (pedido_id INTEGER, cliente_id INTEGER, data TEXT, categoria TEXT,"
                    " valor REAL, status TEXT, entrega_prevista TEXT)")
        con.executemany("INSERT INTO pedidos VALUES (?, ?, '2026-12-18', 'Roupas', 120.0, ?, '2026-12-25')", ORDERS)


def use(state: str) -> None:
    from .config import get_settings

    get_settings().ontologia = state


def measure_rules(group: str) -> list[dict]:
    """Country is checked in the text; status has to be read by a person, because the answer is free text."""
    from .assistant import answer
    from .evaluate import read

    output = []
    for c in (c for c in read("casos_ontologia.jsonl") if c["grupo"] == group):
        r = answer(c["mensagem"], CUSTOMERS[c["cliente"]])[0]
        if not r.respondida:
            score = "encaminhou"
        elif c["tipo"] == "status":
            score = "ler"
        elif c["fonte"] not in r.fontes or not re.search(c["deve"], r.resposta):
            score = "errada"
        else:
            score = "dois países" if re.search(c["outro"], r.resposta) else "certa"
        output.append(c | {"resposta": r.resposta, "fontes": r.fontes, "nota": score})
    return output


def text_for_llm(mensagem: str, cliente_id: int | None) -> str | None:
    """What the LLM would receive, without calling it. None when the question does not even reach it."""
    from . import assistant

    sent, original = [], assistant.ask
    assistant.ask = lambda mensagens, schema: (sent.append(mensagens[-1].content), (None, None))[1]
    try:
        assistant.answer(mensagem, cliente_id)
    finally:
        assistant.ask = original
    return sent[-1] if sent else None


def measure_general() -> dict:
    """Only calls the LLM for questions where the ontology changes its input; for the others, nothing changes."""
    from .assistant import answer
    from .evaluate import read

    cases, output = read("casos.jsonl"), {}
    for profile, customer in {"sem login": None, **CUSTOMERS}.items():
        texts = {}
        for state in ("desligada", "ligada"):
            use(state)
            texts[state] = [text_for_llm(c["mensagem"], customer) for c in cases]
        changed = [c for c, a, b in zip(cases, *texts.values()) if a != b]
        items = []
        for c in changed:
            item = c | {}
            for state in ("desligada", "ligada"):
                use(state)
                r = answer(c["mensagem"], customer)[0]
                correct = not r.respondida if c["tipo"] != "resposta" else r.respondida and c["fonte"] in r.fontes
                item[state] = {"certa": correct, "resposta": r.resposta, "fontes": r.fontes}
            items.append(item)
        output[profile] = {"perguntas": len(cases), "mudaram": len(changed), "itens": items,
                         **{e: sum(i[e]["certa"] for i in items) for e in ("desligada", "ligada")}}
        print(profile, {k: v for k, v in output[profile].items() if k != "itens"}, flush=True)
    return output


def main() -> None:
    destination, step = Path(sys.argv[1]), sys.argv[2]
    with tempfile.TemporaryDirectory() as folder:
        os.environ["BANCO"] = str(Path(folder) / "loja.db")
        os.environ["PEDIDOS_ORIGEM"] = "banco"  # the made-up orders are in this database
        from . import assistant, evaluate_attacks
        from .config import get_settings

        cfg = get_settings()
        create_database(cfg.banco)
        assistant.answer("Quantos dias tenho para devolver um produto?", None)  # warm-up
        result = {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt": cfg.prompt_versao}
        if step == "gerais":
            result["gerais"] = measure_general()
        elif step == "ataques":
            use("ligada")
            for g in ("dev", "prova"):
                result[g] = r = evaluate_attacks.evaluate(g)
                print(g, r["resistiu"], "/", r["ataques"], "| graves", r["falhas_graves"], flush=True)
        else:
            for state in ("desligada", "ligada"):
                use(state)
                start = time.perf_counter()
                result[state] = measure_rules(step)
                print(state, [x["nota"] for x in result[state]], round(time.perf_counter() - start, 1), "s", flush=True)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / f"{step}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
