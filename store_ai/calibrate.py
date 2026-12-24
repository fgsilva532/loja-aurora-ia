"""Chooses the minimum search score for the active embeddings model. Run: python -m store_ai.calibrate [pt|en]

Uses only the "dev" and "search_dev" groups; the test groups are reserved for measuring the result.
The score comes from a calculation over the search, without the LLM. The ones for qwen3-embedding (0.387 in both languages)
were chosen with the LLM included, because it also refuses some of the questions that have no answer. In English, the
calculation alone gave 0.541, which sent too many questions to the team.
"""

import json
import sys

from .evaluate import read
from .search import MIN_SCORES, Searcher, get_searcher
from .config import get_settings
from .languages import PACKS


def choose_score(searcher: Searcher, cases: list[dict]) -> float:
    points = []
    for c in cases:
        best = searcher.search_for(c["message"], k=1)[0]
        # Answering is only right if the first passage is the expected one.
        points.append((best.score, best.id == c.get("source")))
    scores = sorted({n for n, _ in points})
    # Cutoffs sit halfway between two neighbouring scores; on a tie, the most cautious one wins.
    cutoffs = [(a + b) / 2 for a, b in zip(scores, scores[1:])]

    def hits(cutoff: float) -> int:
        return sum(right if score >= cutoff else not right for score, right in points)

    return round(max(cutoffs, key=lambda c: (hits(c), c)), 3)


def main() -> None:
    model, scores = get_settings().embeddings_id, json.loads(MIN_SCORES.read_text(encoding="utf-8"))
    for language in sys.argv[1:] or PACKS:
        score = choose_score(get_searcher(language), [
            c for name in ("questions.jsonl", "search_questions.jsonl") for c in read(name, language) if c["group"] in ("dev", "search_dev")])
        previous = scores.setdefault(model, {}).get(language)
        scores[model][language] = score
        print(f"{model} ({language}): minimum score {score} (before: {previous})")
    MIN_SCORES.write_text(json.dumps(scores, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
