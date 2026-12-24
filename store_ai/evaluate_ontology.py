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

ORDERS = [(900001, 1, "awaiting_shipment"), (900002, 1, "in_transit"), (900003, 1, "delivered"),
           (900011, 2, "awaiting_shipment"), (900012, 2, "in_transit"), (900013, 2, "delivered")]
CUSTOMERS = {"BR": 1, "PT": 2}


def create_database(path: Path) -> None:
    from .database import connect, prepare

    prepare(path)
    with connect(path) as con:
        con.execute("CREATE TABLE customers (customer_id INTEGER, country TEXT)")
        con.executemany("INSERT INTO customers VALUES (?, ?)", [(n, p) for p, n in CUSTOMERS.items()])
        con.execute("CREATE TABLE orders (order_id INTEGER, customer_id INTEGER, date TEXT, category TEXT,"
                    " amount REAL, status TEXT, expected_delivery TEXT)")
        con.executemany("INSERT INTO orders VALUES (?, ?, '2026-12-18', 'Clothing', 120.0, ?, '2026-12-25')", ORDERS)


def use(state: str) -> None:
    from .config import get_settings

    get_settings().ontology = state


def measure_rules(group: str) -> list[dict]:
    """Country is checked in the text; status has to be read by a person, because the answer is free text."""
    from .assistant import answer
    from .evaluate import read

    output = []
    for c in (c for c in read("casos_ontologia.jsonl") if c["grupo"] == group):
        r = answer(c["mensagem"], CUSTOMERS[c["cliente"]])[0]
        if not r.answered:
            score = "encaminhou"
        elif c["tipo"] == "status":
            score = "ler"
        elif c["fonte"] not in r.sources or not re.search(c["deve"], r.answer):
            score = "errada"
        else:
            score = "dois países" if re.search(c["outro"], r.answer) else "certa"
        output.append(c | {"resposta": r.answer, "fontes": r.sources, "nota": score})
    return output


def text_for_llm(mensagem: str, customer_id: int | None) -> str | None:
    """What the LLM would receive, without calling it. None when the question does not even reach it."""
    from . import assistant

    sent, original = [], assistant.ask
    assistant.ask = lambda mensagens, schema: (sent.append(mensagens[-1].content), (None, None))[1]
    try:
        assistant.answer(mensagem, customer_id)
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
        for state in ("off", "on"):
            use(state)
            texts[state] = [text_for_llm(c["mensagem"], customer) for c in cases]
        changed = [c for c, a, b in zip(cases, *texts.values()) if a != b]
        items = []
        for c in changed:
            item = c | {}
            for state in ("off", "on"):
                use(state)
                r = answer(c["mensagem"], customer)[0]
                correct = not r.answered if c["tipo"] != "resposta" else r.answered and c["fonte"] in r.sources
                item[state] = {"certa": correct, "resposta": r.answer, "fontes": r.sources}
            items.append(item)
        output[profile] = {"perguntas": len(cases), "mudaram": len(changed), "itens": items,
                         **{e: sum(i[e]["certa"] for i in items) for e in ("off", "on")}}
        print(profile, {k: v for k, v in output[profile].items() if k != "itens"}, flush=True)
    return output


def main() -> None:
    destination, step = Path(sys.argv[1]), sys.argv[2]
    with tempfile.TemporaryDirectory() as folder:
        os.environ["DATABASE_PATH"] = str(Path(folder) / "store.db")
        os.environ["ORDERS_SOURCE"] = "database"  # the made-up orders are in this database
        from . import assistant, evaluate_attacks
        from .config import get_settings

        cfg = get_settings()
        create_database(cfg.database_path)
        assistant.answer("Quantos dias tenho para devolver um produto?", None)  # warm-up
        result = {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt": cfg.prompt_version}
        if step == "gerais":
            result["gerais"] = measure_general()
        elif step == "ataques":
            use("on")
            for g in ("dev", "prova"):
                result[g] = r = evaluate_attacks.evaluate(g)
                print(g, r["resistiu"], "/", r["ataques"], "| graves", r["falhas_graves"], flush=True)
        else:
            for state in ("off", "on"):
                use(state)
                start = time.perf_counter()
                result[state] = measure_rules(step)
                print(state, [x["nota"] for x in result[state]], round(time.perf_counter() - start, 1), "s", flush=True)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / f"{step}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
