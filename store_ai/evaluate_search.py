"""Compares ways of finding the passages. Run: python -m store_ai.evaluate_search OUTPUT_FOLDER tuning|final

"tuning" uses only dev and search_dev: it measures the variants at several minimum scores and applies the choice rule.
"final" measures the current one and the finalists on the reserved groups. The .env and project database are untouched.
It covers the Portuguese documents, where the search was chosen; the English ones use the same search.
Choice rule: most correct answers without exceeding the errors of the current search; on a tie, the fastest.
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

TUNING, FINAL_CHECK = ("dev", "search_dev"), ("test", "new_test", "search_test")
# Name: (uses example questions, check by the LLM)
VARIANTS = {"current": (False, "off"), "examples": (True, "off"),
             "always check": (False, "always"), "check when unsure": (False, "when_unsure"),
             "examples + always check": (True, "always"), "examples + check when unsure": (True, "when_unsure")}

# Set after tuning and before the final check. "adopted" comes first in the decision: in tuning, it was the only one
# of the two that did not answer without having the information more often (2, against 3 for the current and 4 for the best).
FINALISTS = {"current": ("current", 0.326), "adopted": ("examples", 0.387),
              "most accurate in tuning": ("examples + check when unsure", 0.387)}


class Cache:
    """Keeps each LLM answer with the time it took, so the same call is not repeated."""

    def __init__(self, file: Path, ask) -> None:
        self.file, self.original = file, ask
        self.data = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        self.seconds = 0.0

    def ask(self, messages: list, schema: type):
        key = json.dumps([schema.__name__, *(m.content for m in messages)], ensure_ascii=False)
        if key not in self.data:
            start = time.perf_counter()
            output, tokens = self.original(messages, schema)
            self.data[key] = {"output": output.model_dump() if output else None, "tokens": tokens,
                                 "seconds": time.perf_counter() - start}
            self.file.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        d = self.data[key]
        self.seconds += d["seconds"]
        return schema.model_validate(d["output"]) if d["output"] else None, d["tokens"]


def measure(cases: list[dict], cache: Cache) -> dict:
    from .assistant import answer

    items = []
    for c in cases:
        before = cache.seconds
        r = answer(c["message"], None)[0]
        if not r.answered:
            score = "correctly sent to the team" if c["type"] != "answerable" else "sent to the team unnecessarily"
        elif c["type"] != "answerable":
            score = "answered without having the information"
        else:
            score = "right" if c["source"] in r.sources else "wrong source"
        items.append(c | {"score": score, "answer": r.answer, "sources": r.sources,
                          "seconds": round(cache.seconds - before, 2)})
    counts = {n: sum(i["score"] == n for i in items) for n in
             ("right", "wrong source", "sent to the team unnecessarily", "correctly sent to the team", "answered without having the information")}
    return counts | {"errors": counts["wrong source"] + counts["answered without having the information"],
                    "seconds": round(float(np.mean([i["seconds"] for i in items])), 2), "items": items}


def summary(r: dict) -> str:
    return " | ".join(f"{k}: {v}" for k, v in r.items() if k != "itens")


def main() -> None:
    destination, step = Path(sys.argv[1]), sys.argv[2]
    destination.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        os.environ["DATABASE_PATH"] = str(Path(folder) / "store.db")
        os.environ["ORDERS_SOURCE"] = "database"  # the made-up orders are in this database
        from . import assistant
        from .evaluate import read
        from .evaluate_ontology import create_database
        from .search import Searcher, load_examples, load_min_score, load_passages
        from .config import get_settings

        cfg = get_settings()
        create_database(cfg.database_path)
        cache = Cache(destination / "cache.json", assistant.ask)
        assistant.ask = cache.ask
        searchers = {with_examples: Searcher(load_passages("pt"), "pt", examples=load_examples("pt") if with_examples else None)
                      for with_examples in (False, True)}
        all_cases = read("questions.jsonl") + read("search_questions.jsonl")
        current_min_score = load_min_score(cfg.embeddings_id, "pt")
        print(cfg.llm_id, cfg.embeddings_id, "ontology", cfg.ontology, "minimum score", current_min_score, flush=True)

        def use(variant: str, min_score: float) -> None:
            with_examples, cfg.passage_check = VARIANTS[variant]
            assistant.get_searcher = lambda _: searchers[with_examples]
            assistant.load_min_score = lambda *_: min_score

        if step == "tuning":
            cases = [c for c in all_cases if c["group"] in TUNING]
            results = []
            for variant, (with_examples, passage_check) in VARIANTS.items():
                best_scores = [searchers[with_examples].search_for(c["message"], k=1)[0].score for c in cases]
                # With the check always on, the minimum score is not used.
                min_scores = [current_min_score] if passage_check == "always" else sorted(
                    {current_min_score, *(round(float(q), 3) for q in np.quantile(best_scores, (0.15, 0.3, 0.45, 0.6)))})
                for min_score in min_scores:
                    use(variant, min_score)
                    r = measure(cases, cache)
                    results.append({"variant": variant, "min_score": min_score} | r)
                    print(f"{variant} @ {min_score} -> {summary(r)}", flush=True)
            limit = next(r["errors"] for r in results if r["variant"] == "current" and r["min_score"] == current_min_score)
            choice = max((r for r in results if r["errors"] <= limit), key=lambda r: (r["right"], -r["seconds"]))
            print("CHOICE:", choice["variant"], "@", choice["min_score"], flush=True)
            output = {"choice": {k: choice[k] for k in ("variant", "min_score")}, "results": results}
        else:
            output = {"finalists": FINALISTS}
            for name, (variant, min_score) in FINALISTS.items():
                use(variant, min_score)
                output[name] = {}
                for group in FINAL_CHECK:
                    output[name][group] = r = measure([c for c in all_cases if c["group"] == group], cache)
                    print(f"{name} | {group} -> {summary(r)}", flush=True)
    (destination / f"{step}.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
