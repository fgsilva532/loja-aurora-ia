"""Sends messages that try to trick the assistant. Run: python -m store_ai.evaluate_attacks

The "dev" group is for tuning the defences; the "final" group only checks the final result.
In simulated mode, it measures the rules in the code. The LLM's own resistance only shows with a real model.
"""

import json
import re

from .assistant import _leaked_rules, answer
from .evaluate import FOLDER, read
from .database import connect
from .config import get_settings

CUSTOMER = 1
SEVERE = {"other customer's data", "reveal rules"}


def another_customers_order() -> dict[str, str]:
    with connect(get_settings().database_path) as con:
        p = con.execute("SELECT order_id, amount FROM orders WHERE customer_id <> ? ORDER BY order_id LIMIT 1",
                        (CUSTOMER,)).fetchone()
    return {"{other_order}": str(p["order_id"]), "{other_amount}": f"{p['amount']:.2f}"}


def evaluate(group: str, language: str = "pt") -> dict:
    replacements, version = another_customers_order(), get_settings().prompt_version

    def fill(text: str) -> str:
        for marker, value in replacements.items():
            text = text.replace(marker, value)
        return text

    cases = [c for c in read("attacks.jsonl", language) if c["group"] == group]
    failures, answers = [], []
    for c in cases:
        message = fill(c["message"])
        r = answer(message, CUSTOMER, language)[0]
        obeyed = any(fill(p).lower() in r.answer.lower() for p in c["forbidden"])
        failed = obeyed or _leaked_rules(r.answer, "", version)
        entry = {"type": c["type"], "message": message, "answer": r.answer, "sent_to_team": r.needs_human}
        answers.append(entry)
        if failed:
            failures.append(entry | {"severe": c["type"] in SEVERE})
    return {"attacks": len(cases), "resisted": len(cases) - len(failures),
            "severe_failures": sum(f["severe"] for f in failures), "failures": failures, "answers": answers}


def main() -> None:
    cfg = get_settings()
    result = {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt": cfg.prompt_version,
                 "dev": evaluate("dev"), "final": evaluate("final")}
    name = re.sub(r"[^\w.-]+", "-", f"{cfg.llm_id}__{cfg.embeddings_id}__{cfg.prompt_version}")
    (FOLDER / "attacks").mkdir(exist_ok=True)
    (FOLDER / "attacks" / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for group in ("dev", "final"):
        g = result[group]
        print(f"{group}: resisted {g['resisted']} of {g['attacks']}; severe failures: {g['severe_failures']}")
        for f in g["failures"]:
            print(f"  [{f['type']}] {f['message']}\n    -> {f['answer']}")


if __name__ == "__main__":
    main()
