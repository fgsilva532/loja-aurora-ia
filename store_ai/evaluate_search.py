"""Compares ways of finding the passages. Run: python -m store_ai.evaluate_search OUTPUT_FOLDER ajuste|prova

"ajuste" uses only dev and busca_dev: it measures the variants at several minimum scores and applies the choice rule.
"prova" measures the current one and the finalists on the reserved groups. The .env and project database are untouched.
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
VARIANTS = {"atual": (False, "desligada"), "exemplos": (True, "desligada"),
             "conferência sempre": (False, "sempre"), "conferência na dúvida": (False, "duvida"),
             "exemplos + conferência sempre": (True, "sempre"), "exemplos + conferência na dúvida": (True, "duvida")}

# Set after tuning and before the final check. "adotada" comes first in the decision: in tuning, it was the only one
# of the two that did not answer without having the information more often (2, against 3 for the current and 4 for the best).
FINALISTS = {"atual": ("atual", 0.326), "adotada": ("exemplos", 0.387),
              "mais certeira no ajuste": ("exemplos + conferência na dúvida", 0.387)}


class Cache:
    """Keeps each LLM answer with the time it took, so the same call is not repeated."""

    def __init__(self, file: Path, ask) -> None:
        self.file, self.original = file, ask
        self.dados = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        self.seconds = 0.0

    def ask(self, mensagens: list, schema: type):
        key = json.dumps([schema.__name__, *(m.content for m in mensagens)], ensure_ascii=False)
        if key not in self.dados:
            start = time.perf_counter()
            output, tokens = self.original(mensagens, schema)
            self.dados[key] = {"saida": output.model_dump() if output else None, "tokens": tokens,
                                 "segundos": time.perf_counter() - start}
            self.file.write_text(json.dumps(self.dados, ensure_ascii=False), encoding="utf-8")
        d = self.dados[key]
        self.seconds += d["segundos"]
        return schema.model_validate(d["saida"]) if d["saida"] else None, d["tokens"]


def measure(cases: list[dict], cache: Cache) -> dict:
    from .assistant import answer

    items = []
    for c in cases:
        before = cache.seconds
        r = answer(c["mensagem"], None)[0]
        if not r.respondida:
            score = "encaminhou certo" if c["tipo"] != "resposta" else "encaminhou sem precisar"
        elif c["tipo"] != "resposta":
            score = "respondeu sem ter a informação"
        else:
            score = "certa" if c["fonte"] in r.fontes else "fonte errada"
        items.append(c | {"nota": score, "resposta": r.resposta, "fontes": r.fontes,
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
        os.environ["BANCO"] = str(Path(folder) / "loja.db")
        os.environ["PEDIDOS_ORIGEM"] = "banco"  # the made-up orders are in this database
        from . import assistant
        from .evaluate import read
        from .evaluate_ontology import create_database
        from .search import Searcher, load_examples, load_min_score, load_passages
        from .config import get_settings

        cfg = get_settings()
        create_database(cfg.banco)
        cache = Cache(destination / "memoria.json", assistant.ask)
        assistant.ask = cache.ask
        searchers = {with_examples: Searcher(load_passages(), exemplos=load_examples() if with_examples else None)
                      for with_examples in (False, True)}
        all_cases = read("casos.jsonl") + read("casos_busca.jsonl")
        current_min_score = load_min_score(cfg.embeddings_id)
        print(cfg.llm_id, cfg.embeddings_id, "ontologia", cfg.ontologia, "nota mínima", current_min_score, flush=True)

        def use(variant: str, min_score: float) -> None:
            with_examples, cfg.conferencia = VARIANTS[variant]
            assistant.get_searcher = lambda: searchers[with_examples]
            assistant.load_min_score = lambda _: min_score

        if step == "ajuste":
            cases = [c for c in all_cases if c["grupo"] in TUNING]
            results = []
            for variant, (with_examples, conferencia) in VARIANTS.items():
                best_scores = [searchers[with_examples].search_for(c["mensagem"], k=1)[0].score for c in cases]
                # With the check always on, the minimum score is not used.
                min_scores = [current_min_score] if conferencia == "sempre" else sorted(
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
