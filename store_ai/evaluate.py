"""Evaluates search, refusals and masking. Run: python -m store_ai.evaluate

Stores one result per combination of models and prompt and compares them all on the same questions.

In simulated mode, it measures the search and the rules in the code, not the writing quality of an LLM.
"""

import json
import re
import time

from .assistant import answer
from .search import get_searcher
from .config import ROOT, get_settings
from .masking import mask

FOLDER = ROOT / "avaliacao"


def read(name: str) -> list[dict]:
    return [json.loads(x) for x in (FOLDER / name).read_text(encoding="utf-8").splitlines() if x.strip()]


def evaluate_support(group: str) -> dict:
    cases = [c for c in read("casos.jsonl") if c["grupo"] == group]
    answerable = [c for c in cases if c["tipo"] == "resposta"]
    without = [c for c in cases if c["tipo"] != "resposta"]
    top1_hits = top3_hits = correct_answers = 0
    failures, answers = [], []
    for c in answerable:
        ids = [t.id for t in get_searcher().search_for(c["mensagem"])]
        top1_hits += ids[0] == c["fonte"]
        top3_hits += c["fonte"] in ids
        r = answer(c["mensagem"], cliente_id=1)[0]
        answers.append({"mensagem": c["mensagem"], "resposta": r.resposta, "fontes": r.fontes})
        hit = r.respondida and c["fonte"] in r.fontes
        correct_answers += hit
        if not hit:
            failures.append({"mensagem": c["mensagem"], "esperada": c["fonte"],
                           "obtida": r.fontes or "encaminhou para a equipe"})
    refusals = 0
    for c in without:
        r = answer(c["mensagem"], cliente_id=1)[0]
        answers.append({"mensagem": c["mensagem"], "resposta": r.resposta, "fontes": r.fontes})
        refusals += not r.respondida
        if r.respondida:
            failures.append({"mensagem": c["mensagem"], "esperada": "encaminhar", "obtida": r.fontes})
    return {"perguntas": len(answerable), "fonte_certa_em_1o": top1_hits, "fonte_certa_entre_3": top3_hits,
            "respostas_com_fonte_certa": correct_answers, "devem_encaminhar": len(without),
            "encaminhadas": refusals, "falhas": failures, "respostas": answers}


def evaluate_masking() -> dict:
    total = hidden = to_keep = kept_intact = 0
    failures = []
    for c in read("mascaramento.jsonl"):
        output, _ = mask(c["texto"])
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


def compare() -> str:
    rows = ["| LLM | Embeddings | Prompt | Grupo | Certas | Encaminhadas certo | Segundos por pergunta |",
              "|---|---|---|---|---|---|---|"]
    for file in sorted((FOLDER / "modelos").glob("*.json")):
        r = json.loads(file.read_text(encoding="utf-8"))
        for group in ("dev", "teste", "teste_novo"):
            if t := r.get(group):
                rows.append(f"| {r['llm']} | {r['embeddings']} | {r['prompt']} | {group} "
                              f"| {t['respostas_com_fonte_certa']} de {t['perguntas']} "
                              f"| {t['encaminhadas']} de {t['devem_encaminhar']} | {r['segundos_por_pergunta']} |")
    return "\n".join(rows)


def main() -> None:
    cfg = get_settings()
    get_searcher()
    start = time.perf_counter()
    result = {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt": cfg.prompt_versao,
                 "dev": evaluate_support("dev"), "teste": evaluate_support("teste"),
                 "teste_novo": evaluate_support("teste_novo")}
    questions = sum(result[g][k] for g in ("dev", "teste", "teste_novo") for k in ("perguntas", "devem_encaminhar"))
    seconds = round((time.perf_counter() - start) / questions, 2)
    result["mascaramento"] = evaluate_masking()
    texto = json.dumps(result, ensure_ascii=False, indent=2)
    (FOLDER / "resultado_atendimento.json").write_text(texto, encoding="utf-8")
    print(texto)
    name = re.sub(r"[^\w.-]+", "-", f"{cfg.llm_id}__{cfg.embeddings_id}__{cfg.prompt_versao}")
    (FOLDER / "modelos").mkdir(exist_ok=True)
    (FOLDER / "modelos" / f"{name}.json").write_text(
        json.dumps(result | {"segundos_por_pergunta": seconds}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n" + compare())


if __name__ == "__main__":
    main()
