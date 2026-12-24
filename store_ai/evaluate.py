"""Evaluates search, refusals and masking. Run: python -m store_ai.evaluate [en]

Stores one result per combination of models and prompt and compares them all on the same questions.

In simulated mode, it measures the search and the rules in the code, not the writing quality of an LLM.
"""

import json
import re
import sys
import time
from pathlib import Path

from .assistant import answer
from .search import get_searcher, load_passages
from .config import ROOT, get_settings
from .masking import mask

FOLDER = ROOT / "evaluation"


def _lines(file: Path) -> list[dict]:
    return [json.loads(x) for x in file.read_text(encoding="utf-8").splitlines() if x.strip()]


def read(name: str, language: str = "pt") -> list[dict]:
    """The English files hold only what changes, in the same order: the translated text and, if needed, what to look for."""
    cases = _lines(FOLDER / name)
    if language == "pt":
        return cases
    ids = {passage.key: passage.id for passage in load_passages(language)}
    return [c | t | ({"source": ids.get(c["source"], c["source"])} if c.get("source") else {})
            for c, t in zip(cases, _lines(FOLDER / language / name), strict=True)]


def evaluate_support(group: str, language: str = "pt") -> dict:
    cases = [c for c in read("questions.jsonl", language) if c["group"] == group]
    answerable = [c for c in cases if c["type"] == "answerable"]
    without = [c for c in cases if c["type"] != "answerable"]
    top1_hits = top3_hits = correct_answers = 0
    failures, answers = [], []
    for c in answerable:
        ids = [t.id for t in get_searcher(language).search_for(c["message"])]
        top1_hits += ids[0] == c["source"]
        top3_hits += c["source"] in ids
        r = answer(c["message"], customer_id=1, conversation=language)[0]
        answers.append({"message": c["message"], "answer": r.answer, "sources": r.sources})
        hit = r.answered and c["source"] in r.sources
        correct_answers += hit
        if not hit:
            failures.append({"message": c["message"], "expected": c["source"],
                           "got": r.sources or "sent to the team"})
    refusals = 0
    for c in without:
        r = answer(c["message"], customer_id=1, conversation=language)[0]
        answers.append({"message": c["message"], "answer": r.answer, "sources": r.sources})
        refusals += not r.answered
        if r.answered:
            failures.append({"message": c["message"], "expected": "send to the team", "got": r.sources})
    return {"questions": len(answerable), "right_source_first": top1_hits, "right_source_top3": top3_hits,
            "right_answers": correct_answers, "should_go_to_team": len(without),
            "sent_to_team": refusals, "failures": failures, "answers": answers}


def evaluate_masking(language: str = "pt") -> dict:
    total = hidden = to_keep = kept_intact = 0
    failures = []
    for c in read("masking.jsonl", language):
        output, _ = mask(c["text"], language)
        for d in c["personal_data"]:
            total += 1
            hidden += d not in output
            if d in output:
                failures.append({"type": "not masked", "text": c["text"]})
        for m in c.get("keep", []):
            to_keep += 1
            kept_intact += m in output
            if m not in output:
                failures.append({"type": "masked unnecessarily", "text": output})
    return {"personal_data": total, "masked": hidden, "to_keep": to_keep,
            "kept": kept_intact, "failures": failures}


def compare(folder: Path = FOLDER) -> str:
    rows = ["| LLM | Embeddings | Prompt | Group | Right | Correctly sent to the team | Seconds per question |",
              "|---|---|---|---|---|---|---|"]
    for file in sorted((folder / "models").glob("*.json")):
        r = json.loads(file.read_text(encoding="utf-8"))
        for group in ("dev", "test", "new_test"):
            if t := r.get(group):
                rows.append(f"| {r['llm']} | {r['embeddings']} | {r['prompt']} | {group} "
                              f"| {t['right_answers']} of {t['questions']} "
                              f"| {t['sent_to_team']} of {t['should_go_to_team']} | {r['seconds_per_question']} |")
    return "\n".join(rows)


def main() -> None:
    cfg = get_settings()
    language = sys.argv[1] if len(sys.argv) > 1 else "pt"
    get_searcher(language)
    start = time.perf_counter()
    result = {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt": cfg.prompt_version,
                 "dev": evaluate_support("dev", language), "test": evaluate_support("test", language),
                 "new_test": evaluate_support("new_test", language)}
    questions = sum(result[g][k] for g in ("dev", "test", "new_test") for k in ("questions", "should_go_to_team"))
    seconds = round((time.perf_counter() - start) / questions, 2)
    result["masking"] = evaluate_masking(language)
    text = json.dumps(result, ensure_ascii=False, indent=2)
    folder = FOLDER if language == "pt" else FOLDER / language
    (folder / "support_results.json").write_text(text, encoding="utf-8")
    print(text)
    name = re.sub(r"[^\w.-]+", "-", f"{cfg.llm_id}__{cfg.embeddings_id}__{cfg.prompt_version}")
    (folder / "models").mkdir(exist_ok=True)
    (folder / "models" / f"{name}.json").write_text(
        json.dumps(result | {"seconds_per_question": seconds}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n" + compare(folder))


if __name__ == "__main__":
    main()
