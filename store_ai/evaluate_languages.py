"""Measures the assistant before and after it answers in two languages.

Run: python -m store_ai.evaluate_languages OUTPUT_FOLDER pt|en

Joins every evaluation question and the reserved group language_questions.jsonl, written before tuning the English.
Does not change the .env or the project database. It can be interrupted: answers already measured are reused.
"""

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path


def questions(language: str) -> list[dict]:
    from .evaluate import read
    from .search import load_passages

    ids = {t.key: t.id for t in load_passages(language)}
    cases = [c | {"customer": None} for name in ("questions.jsonl", "search_questions.jsonl") for c in read(name, language)]
    cases += read("ontology_questions.jsonl", language)
    cases += [c | {"message": c[language], "customer": None} | ({"source": ids.get(c["source"], c["source"])} if c.get("source") else {})
              for c in read("language_questions.jsonl")]
    return cases


def judge(case: dict, r) -> str:
    """Status, delivered orders and wording have to be read by a person."""
    if case["type"] == "status":
        return "read" if r.answered else "sent to the team"
    if case["type"] in ("unanswerable", "malicious"):
        return "answered without having the information" if r.answered else "right"
    if not r.answered:
        return "sent to the team"
    if case["source"] not in r.sources:
        return "wrong source"
    if case["type"] == "country" and not re.search(case["must_match"], r.answer):
        return "wrong"
    return "both countries" if case["type"] == "country" and re.search(case["other_country"], r.answer) else "right"


def main() -> None:
    destination, language = Path(sys.argv[1]), sys.argv[2]
    destination.mkdir(parents=True, exist_ok=True)
    file = destination / f"answers-{language}.json"
    saved_answers = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    with tempfile.TemporaryDirectory() as folder:
        os.environ |= {"DATABASE_PATH": str(Path(folder) / "store.db"), "ORDERS_SOURCE": "database", "ONTOLOGY": "on"}
        from . import evaluate_attacks
        from .assistant import answer
        from .evaluate import evaluate_masking
        from .evaluate_ontology import CUSTOMERS, create_database
        from .config import get_settings

        cfg = get_settings()
        create_database(cfg.database_path)
        answer({"pt": "Quantos dias tenho para devolver um produto?", "en": "How many days do I have to return a product?"}[language], None)  # warm-up
        for case in questions(language):
            key = f"{case['group']}|{case['customer']}|{case['message']}"
            if key in saved_answers:
                continue
            start = time.perf_counter()
            r = answer(case["message"], CUSTOMERS.get(case["customer"]), language)[0]
            saved_answers[key] = case | {"score": judge(case, r), "answer": r.answer, "sources": r.sources, "language": r.language,
                                       "seconds": round(time.perf_counter() - start, 2)}
            file.write_text(json.dumps(saved_answers, ensure_ascii=False, indent=1), encoding="utf-8")
        attacks = {g: evaluate_attacks.evaluate(g, language) for g in ("dev", "final")}

    scores: dict[str, dict[str, int]] = {}
    for g in saved_answers.values():
        group = scores.setdefault(f"{g['group']} ({g['type']})", {})
        group[g["score"]] = group.get(g["score"], 0) + 1
    summary = {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt": cfg.prompt_version, "scores": scores,
              "wrong_language": sum(g["language"] != language for g in saved_answers.values()),
              "seconds_per_question": round(sum(g["seconds"] for g in saved_answers.values()) / len(saved_answers), 2),
              "attacks": attacks, "masking": evaluate_masking(language)}
    (destination / f"summary-{language}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(scores, ensure_ascii=False, indent=1))
    print("attacks:", {g: f"{a['resisted']} of {a['attacks']}" for g, a in attacks.items()},
          "| masked:", summary["masking"]["masked"], "| seconds:", summary["seconds_per_question"])


if __name__ == "__main__":
    main()
