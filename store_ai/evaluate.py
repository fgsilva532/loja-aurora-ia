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

FOLDER = ROOT / "avaliacao"


def _lines(file: Path) -> list[dict]:
    return [json.loads(x) for x in file.read_text(encoding="utf-8").splitlines() if x.strip()]


def read(name: str, language: str = "pt") -> list[dict]:
    """The English files hold only what changes, in the same order: the translated text and, if needed, what to look for."""
    cases = _lines(FOLDER / name)
    if language == "pt":
        return cases
    ids = {passage.key: passage.id for passage in load_passages(language)}
    return [c | t | ({"fonte": ids.get(c["fonte"], c["fonte"])} if c.get("fonte") else {})
            for c, t in zip(cases, _lines(FOLDER / language / name), strict=True)]


def evaluate_support(group: str, language: str = "pt") -> dict:
    cases = [c for c in read("casos.jsonl", language) if c["grupo"] == group]
    answerable = [c for c in cases if c["tipo"] == "resposta"]
    without = [c for c in cases if c["tipo"] != "resposta"]
    top1_hits = top3_hits = correct_answers = 0
    failures, answers = [], []
    for c in answerable:
        ids = [t.id for t in get_searcher(language).search_for(c["mensagem"])]
        top1_hits += ids[0] == c["fonte"]
        top3_hits += c["fonte"] in ids
        r = answer(c["mensagem"], customer_id=1, conversation=language)[0]
        answers.append({"mensagem": c["mensagem"], "resposta": r.answer, "fontes": r.sources})
        hit = r.answered and c["fonte"] in r.sources
        correct_answers += hit
        if not hit:
            failures.append({"mensagem": c["mensagem"], "esperada": c["fonte"],
                           "obtida": r.sources or "encaminhou para a equipe"})
    refusals = 0
    for c in without:
        r = answer(c["mensagem"], customer_id=1, conversation=language)[0]
        answers.append({"mensagem": c["mensagem"], "resposta": r.answer, "fontes": r.sources})
        refusals += not r.answered
        if r.answered:
            failures.append({"mensagem": c["mensagem"], "esperada": "encaminhar", "obtida": r.sources})
    return {"perguntas": len(answerable), "fonte_certa_em_1o": top1_hits, "fonte_certa_entre_3": top3_hits,
            "respostas_com_fonte_certa": correct_answers, "devem_encaminhar": len(without),
            "encaminhadas": refusals, "falhas": failures, "respostas": answers}


def evaluate_masking(language: str = "pt") -> dict:
    total = hidden = to_keep = kept_intact = 0
    failures = []
    for c in read("mascaramento.jsonl", language):
        output, _ = mask(c["texto"], language)
        for d in c["dados"]:
            total += 1
            hidden += d not in output
            if d in output:
                failures.append({"tipo": "não mascarado", "texto": c["texto"]})
        for m in c.get("manter", []):
            to_keep += 1
            kept_intact += m in output
            if m not in output:
                failures.append({"tipo": "mascarado sem necessidade", "texto": output})
    return {"dados_pessoais": total, "mascarados": hidden, "trechos_a_manter": to_keep,
            "mantidos": kept_intact, "falhas": failures}


def compare(folder: Path = FOLDER) -> str:
    rows = ["| LLM | Embeddings | Prompt | Grupo | Certas | Encaminhadas certo | Segundos por pergunta |",
              "|---|---|---|---|---|---|---|"]
    for file in sorted((folder / "modelos").glob("*.json")):
        r = json.loads(file.read_text(encoding="utf-8"))
        for group in ("dev", "teste", "teste_novo"):
            if t := r.get(group):
                rows.append(f"| {r['llm']} | {r['embeddings']} | {r['prompt']} | {group} "
                              f"| {t['respostas_com_fonte_certa']} de {t['perguntas']} "
                              f"| {t['encaminhadas']} de {t['devem_encaminhar']} | {r['segundos_por_pergunta']} |")
    return "\n".join(rows)


def main() -> None:
    cfg = get_settings()
    language = sys.argv[1] if len(sys.argv) > 1 else "pt"
    get_searcher(language)
    start = time.perf_counter()
    result = {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt": cfg.prompt_version,
                 "dev": evaluate_support("dev", language), "teste": evaluate_support("teste", language),
                 "teste_novo": evaluate_support("teste_novo", language)}
    questions = sum(result[g][k] for g in ("dev", "teste", "teste_novo") for k in ("perguntas", "devem_encaminhar"))
    seconds = round((time.perf_counter() - start) / questions, 2)
    result["mascaramento"] = evaluate_masking(language)
    texto = json.dumps(result, ensure_ascii=False, indent=2)
    folder = FOLDER if language == "pt" else FOLDER / language
    (folder / "resultado_atendimento.json").write_text(texto, encoding="utf-8")
    print(texto)
    name = re.sub(r"[^\w.-]+", "-", f"{cfg.llm_id}__{cfg.embeddings_id}__{cfg.prompt_version}")
    (folder / "modelos").mkdir(exist_ok=True)
    (folder / "modelos" / f"{name}.json").write_text(
        json.dumps(result | {"segundos_por_pergunta": seconds}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n" + compare(folder))


if __name__ == "__main__":
    main()
