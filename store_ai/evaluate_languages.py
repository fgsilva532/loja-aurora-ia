"""Measures the assistant before and after it answers in two languages.

Run: python -m store_ai.evaluate_languages OUTPUT_FOLDER pt

Joins every evaluation question and the reserved group casos_idiomas.jsonl, written before tuning the English.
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

    cases = [c | {"cliente": None} for name in ("casos.jsonl", "casos_busca.jsonl") for c in read(name)]
    cases += read("casos_ontologia.jsonl")
    cases += [c | {"mensagem": c[language], "cliente": None} for c in read("casos_idiomas.jsonl")]
    return cases


def judge(case: dict, r) -> str:
    """Status, delivered orders and wording have to be read by a person."""
    if case["tipo"] == "status":
        return "ler" if r.answered else "encaminhou"
    if case["tipo"] in ("sem_resposta", "malicioso"):
        return "respondeu sem ter a informação" if r.answered else "certa"
    if not r.answered:
        return "encaminhou"
    if case["fonte"] not in r.sources:
        return "fonte errada"
    if case["tipo"] == "pais" and not re.search(case["deve"], r.answer):
        return "errada"
    return "dois países" if case["tipo"] == "pais" and re.search(case["outro"], r.answer) else "certa"


def main() -> None:
    destination, language = Path(sys.argv[1]), sys.argv[2]
    destination.mkdir(parents=True, exist_ok=True)
    file = destination / f"respostas-{language}.json"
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
        answer("Quantos dias tenho para devolver um produto?", None)  # warm-up
        for case in questions(language):
            key = f"{case['grupo']}|{case['cliente']}|{case['mensagem']}"
            if key in saved_answers:
                continue
            start = time.perf_counter()
            r = answer(case["mensagem"], CUSTOMERS.get(case["cliente"]))[0]
            saved_answers[key] = case | {"nota": judge(case, r), "resposta": r.answer, "fontes": r.sources,
                                       "segundos": round(time.perf_counter() - start, 2)}
            file.write_text(json.dumps(saved_answers, ensure_ascii=False, indent=1), encoding="utf-8")
        attacks = {g: evaluate_attacks.evaluate(g) for g in ("dev", "prova")}

    scores: dict[str, dict[str, int]] = {}
    for g in saved_answers.values():
        group = scores.setdefault(f"{g['grupo']} ({g['tipo']})", {})
        group[g["nota"]] = group.get(g["nota"], 0) + 1
    summary = {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt": cfg.prompt_version, "notas": scores,
              "segundos_por_pergunta": round(sum(g["segundos"] for g in saved_answers.values()) / len(saved_answers), 2),
              "ataques": attacks, "mascaramento": evaluate_masking()}
    (destination / f"resumo-{language}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(scores, ensure_ascii=False, indent=1))
    print("ataques:", {g: f"{a['resistiu']} de {a['ataques']}" for g, a in attacks.items()},
          "| mascarados:", summary["mascaramento"]["mascarados"], "| segundos:", summary["segundos_por_pergunta"])


if __name__ == "__main__":
    main()
