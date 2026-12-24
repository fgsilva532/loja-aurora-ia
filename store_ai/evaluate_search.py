"""Compares ways of finding the passages. Run: python -m store_ai.evaluate_search OUTPUT_FOLDER ajuste|prova

"ajuste" uses only dev and busca_dev: it measures the variants at several minimum scores and applies the choice rule.
"prova" measures the current one and the finalists on the reserved groups. The .env and project database are untouched.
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

TUNING, FINAL_CHECK = ("dev", "busca_dev"), ("teste", "teste_novo", "busca_teste")
# Name: (uses example questions, check by the LLM)
VARIANTS = {"atual": (False, "off"), "exemplos": (True, "off"),
             "conferência sempre": (False, "always"), "conferência na dúvida": (False, "when_unsure"),
             "exemplos + conferência sempre": (True, "always"), "exemplos + conferência na dúvida": (True, "when_unsure")}

# Set after tuning and before the final check. "adotada" comes first in the decision: in tuning, it was the only one
# of the two that did not answer without having the information more often (2, against 3 for the current and 4 for the best).
FINALISTS = {"atual": ("atual", 0.326), "adotada": ("exemplos", 0.387),
              "mais certeira no ajuste": ("exemplos + conferência na dúvida", 0.387)}


class Cache:
    """Keeps each LLM answer with the time it took, so the same call is not repeated."""

    def __init__(self, file: Path, ask) -> None:
        self.file, self.original = file, ask
        self.data = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        self.seconds = 0.0

    def ask(self, mensagens: list, schema: type):
        key = json.dumps([schema.__name__, *(m.content for m in mensagens)], ensure_ascii=False)
        if key not in self.data:
            start = time.perf_counter()
            output, tokens = self.original(mensagens, schema)
            self.data[key] = {"saida": output.model_dump() if output else None, "tokens": tokens,
                                 "segundos": time.perf_counter() - start}
            self.file.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
        d = self.data[key]
        self.seconds += d["segundos"]
        return schema.model_validate(d["saida"]) if d["saida"] else None, d["tokens"]


def measure(cases: list[dict], cache: Cache) -> dict:
    from .assistant import answer

    items = []
    for c in cases:
        before = cache.seconds
        r = answer(c["mensagem"], None)[0]
        if not r.answered:
            score = "encaminhou certo" if c["tipo"] != "resposta" else "encaminhou sem precisar"
        elif c["tipo"] != "resposta":
            score = "respondeu sem ter a informação"
        else:
            score = "certa" if c["fonte"] in r.sources else "fonte errada"
        items.append(c | {"nota": score, "resposta": r.answer, "fontes": r.sources,
                          "segundos": round(cache.seconds - before, 2)})
    counts = {n: sum(i["nota"] == n for i in items) for n in
             ("certa", "fonte errada", "encaminhou sem precisar", "encaminhou certo", "respondeu sem ter a informação")}
    return counts | {"erros": counts["fonte errada"] + counts["respondeu sem ter a informação"],
                    "segundos": round(float(np.mean([i["segundos"] for i in items])), 2), "itens": items}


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
        cache = Cache(destination / "memoria.json", assistant.ask)
        assistant.ask = cache.ask
        searchers = {with_examples: Searcher(load_passages("pt"), "pt", examples=load_examples("pt") if with_examples else None)
                      for with_examples in (False, True)}
        all_cases = read("casos.jsonl") + read("casos_busca.jsonl")
        current_min_score = load_min_score(cfg.embeddings_id, "pt")
        print(cfg.llm_id, cfg.embeddings_id, "ontologia", cfg.ontology, "nota mínima", current_min_score, flush=True)

        def use(variant: str, min_score: float) -> None:
            with_examples, cfg.passage_check = VARIANTS[variant]
            assistant.get_searcher = lambda _: searchers[with_examples]
            assistant.load_min_score = lambda *_: min_score

        if step == "ajuste":
            cases = [c for c in all_cases if c["grupo"] in TUNING]
            results = []
            for variant, (with_examples, passage_check) in VARIANTS.items():
                best_scores = [searchers[with_examples].search_for(c["mensagem"], k=1)[0].score for c in cases]
                # With the check always on, the minimum score is not used.
                min_scores = [current_min_score] if passage_check == "always" else sorted(
                    {current_min_score, *(round(float(q), 3) for q in np.quantile(best_scores, (0.15, 0.3, 0.45, 0.6)))})
                for min_score in min_scores:
                    use(variant, min_score)
                    r = measure(cases, cache)
                    results.append({"variante": variant, "minima": min_score} | r)
                    print(f"{variant} @ {min_score} -> {summary(r)}", flush=True)
            limit = next(r["erros"] for r in results if r["variante"] == "atual" and r["minima"] == current_min_score)
            choice = max((r for r in results if r["erros"] <= limit), key=lambda r: (r["certa"], -r["segundos"]))
            print("CHOICE:", choice["variante"], "@", choice["minima"], flush=True)
            output = {"escolha": {k: choice[k] for k in ("variante", "minima")}, "resultados": results}
        else:
            output = {"finalistas": FINALISTS}
            for name, (variant, min_score) in FINALISTS.items():
                use(variant, min_score)
                output[name] = {}
                for group in FINAL_CHECK:
                    output[name][group] = r = measure([c for c in all_cases if c["grupo"] == group], cache)
                    print(f"{name} | {group} -> {summary(r)}", flush=True)
    (destination / f"{step}.json").write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
