"""Blocks a version that answers worse than the last saved evaluation. Used on GitHub, in simulated mode.

Changing the prompt, the documents or the search is a change too, even if no code test fails.
"""

import json
import sys

from store_ai.evaluate import FOLDER, evaluate_masking, evaluate_support

GROUPS = ("dev", "test", "new_test")


def compare(before: dict, now: dict) -> list[str]:
    """Returns the measures that got worse."""
    pairs = [(g, m) for g in GROUPS for m in ("right_answers", "sent_to_team")] + [("masking", "masked")]
    for group, measure in pairs:
        print(f"{group:9} {measure:14} before {before[group][measure]:3}  now {now[group][measure]:3}")
    return [f"{g}: {m}" for g, m in pairs if now[g][m] < before[g][m]]


def main() -> int:
    worse = []
    for language, folder in (("pt", FOLDER), ("en", FOLDER / "en")):
        print(f"Language: {language}")
        before = json.loads((folder / "support_results.json").read_text(encoding="utf-8"))
        now = {g: evaluate_support(g, language) for g in GROUPS} | {"masking": evaluate_masking(language)}
        worse += [f"{language}: {p}" for p in compare(before, now)]
    print("Got worse in: " + ", ".join(worse) if worse else "No measure got worse.")
    return 1 if worse else 0


if __name__ == "__main__":
    sys.exit(main())
