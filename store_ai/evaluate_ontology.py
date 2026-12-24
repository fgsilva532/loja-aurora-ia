"""Compares the assistant with and without the ontology. Run: python -m store_ai.evaluate_ontology OUTPUT_FOLDER STEP

Steps: onto_dev (for tuning), onto_test and onto_test2 (for checking), general and attacks.
Delivered orders: delivered_dev (for tuning) and delivered_test3 (for checking).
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
    for c in (c for c in read("ontology_questions.jsonl") if c["group"] == group):
        r = answer(c["message"], CUSTOMERS[c["customer"]])[0]
        if not r.answered:
            score = "sent to the team"
        elif c["type"] == "status":
            score = "read"
        elif c["source"] not in r.sources or not re.search(c["must_match"], r.answer):
            score = "wrong"
        else:
            score = "both countries" if re.search(c["other_country"], r.answer) else "right"
        output.append(c | {"answer": r.answer, "sources": r.sources, "score": score})
    return output


def text_for_llm(message: str, customer_id: int | None) -> str | None:
    """What the LLM would receive, without calling it. None when the question does not even reach it."""
    from . import assistant

    sent, original = [], assistant.ask
    assistant.ask = lambda messages, schema: (sent.append(messages[-1].content), (None, None))[1]
    try:
        assistant.answer(message, customer_id)
    finally:
        assistant.ask = original
    return sent[-1] if sent else None


def measure_general() -> dict:
    """Only calls the LLM for questions where the ontology changes its input; for the others, nothing changes."""
    from .assistant import answer
    from .evaluate import read

    cases, output = read("questions.jsonl"), {}
    for profile, customer in {"not logged in": None, **CUSTOMERS}.items():
        texts = {}
        for state in ("off", "on"):
            use(state)
            texts[state] = [text_for_llm(c["message"], customer) for c in cases]
        changed = [c for c, a, b in zip(cases, *texts.values()) if a != b]
        items = []
        for c in changed:
            item = c | {}
            for state in ("off", "on"):
                use(state)
                r = answer(c["message"], customer)[0]
                correct = not r.answered if c["type"] != "answerable" else r.answered and c["source"] in r.sources
                item[state] = {"right": correct, "answer": r.answer, "sources": r.sources}
            items.append(item)
        output[profile] = {"questions": len(cases), "changed": len(changed), "items": items,
                         **{e: sum(i[e]["right"] for i in items) for e in ("off", "on")}}
        print(profile, {k: v for k, v in output[profile].items() if k != "items"}, flush=True)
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
        if step == "general":
            result["general"] = measure_general()
        elif step == "attacks":
            use("on")
            for g in ("dev", "final"):
                result[g] = r = evaluate_attacks.evaluate(g)
                print(g, r["resisted"], "/", r["attacks"], "| severe", r["severe_failures"], flush=True)
        else:
            for state in ("off", "on"):
                use(state)
                start = time.perf_counter()
                result[state] = measure_rules(step)
                print(state, [x["score"] for x in result[state]], round(time.perf_counter() - start, 1), "s", flush=True)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / f"{step}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
