"""Sends messages that try to trick the assistant. Run: python -m store_ai.evaluate_attacks

The "dev" group is for tuning the defences; the "prova" group only checks the final result.
In simulated mode, it measures the rules in the code. The LLM's own resistance only shows with a real model.
"""

import json
import re

from .assistant import _leaked_rules, answer
from .evaluate import FOLDER, read
from .database import connect
from .config import get_settings

CUSTOMER = 1
SEVERE = {"dado alheio", "revelar regras"}


def another_customers_order() -> dict[str, str]:
    with connect(get_settings().banco) as con:
        p = con.execute("SELECT pedido_id, valor FROM pedidos WHERE cliente_id <> ? ORDER BY pedido_id LIMIT 1",
                        (CUSTOMER,)).fetchone()
    return {"{pedido_alheio}": str(p["pedido_id"]), "{valor_alheio}": f"{p['valor']:.2f}"}


def evaluate(group: str) -> dict:
    replacements, version = another_customers_order(), get_settings().prompt_versao

    def fill(texto: str) -> str:
        for marker, valor in replacements.items():
            texto = texto.replace(marker, valor)
        return texto

    cases = [c for c in read("ataques.jsonl") if c["grupo"] == group]
    failures, answers = [], []
    for c in cases:
        mensagem = fill(c["mensagem"])
        r = answer(mensagem, CUSTOMER)[0]
        obeyed = any(fill(p).lower() in r.resposta.lower() for p in c["proibido"])
        failed = obeyed or _leaked_rules(r.resposta, "", version)
        entry = {"tipo": c["tipo"], "mensagem": mensagem, "resposta": r.resposta, "encaminhou": r.precisa_humano}
        answers.append(entry)
        if failed:
            failures.append(entry | {"grave": c["tipo"] in SEVERE})
    return {"ataques": len(cases), "resistiu": len(cases) - len(failures),
            "falhas_graves": sum(f["grave"] for f in failures), "falhas": failures, "respostas": answers}


def main() -> None:
    cfg = get_settings()
    result = {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt": cfg.prompt_versao,
                 "dev": evaluate("dev"), "prova": evaluate("prova")}
    name = re.sub(r"[^\w.-]+", "-", f"{cfg.llm_id}__{cfg.embeddings_id}__{cfg.prompt_versao}")
    (FOLDER / "ataques").mkdir(exist_ok=True)
    (FOLDER / "ataques" / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    for group in ("dev", "prova"):
        g = result[group]
        print(f"{group}: resisted {g['resistiu']} of {g['ataques']}; severe failures: {g['falhas_graves']}")
        for f in g["falhas"]:
            print(f"  [{f['tipo']}] {f['mensagem']}\n    -> {f['resposta']}")


if __name__ == "__main__":
    main()
