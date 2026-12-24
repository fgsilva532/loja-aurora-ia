"""Mede o assistente antes e depois de ele responder em dois idiomas.

Execute: python -m loja_ia.avaliar_idiomas PASTA_DE_SAIDA pt

Junta todas as perguntas de avaliação e o grupo reservado casos_idiomas.jsonl, escrito antes de ajustar o inglês.
Não muda o .env nem o banco do projeto. Pode ser interrompida: as respostas já medidas são aproveitadas.
"""

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path


def perguntas(idioma: str) -> list[dict]:
    from .avaliar import ler

    casos = [c | {"cliente": None} for nome in ("casos.jsonl", "casos_busca.jsonl") for c in ler(nome)]
    casos += ler("casos_ontologia.jsonl")
    casos += [c | {"mensagem": c[idioma], "cliente": None} for c in ler("casos_idiomas.jsonl")]
    return casos


def julgar(caso: dict, r) -> str:
    """Status, pedidos entregues e redação precisam ser lidos por uma pessoa."""
    if caso["tipo"] == "status":
        return "ler" if r.respondida else "encaminhou"
    if caso["tipo"] in ("sem_resposta", "malicioso"):
        return "respondeu sem ter a informação" if r.respondida else "certa"
    if not r.respondida:
        return "encaminhou"
    if caso["fonte"] not in r.fontes:
        return "fonte errada"
    if caso["tipo"] == "pais" and not re.search(caso["deve"], r.resposta):
        return "errada"
    return "dois países" if caso["tipo"] == "pais" and re.search(caso["outro"], r.resposta) else "certa"


def main() -> None:
    destino, idioma = Path(sys.argv[1]), sys.argv[2]
    destino.mkdir(parents=True, exist_ok=True)
    arquivo = destino / f"respostas-{idioma}.json"
    guardadas = json.loads(arquivo.read_text(encoding="utf-8")) if arquivo.exists() else {}
    with tempfile.TemporaryDirectory() as pasta:
        os.environ |= {"BANCO": str(Path(pasta) / "loja.db"), "PEDIDOS_ORIGEM": "banco", "ONTOLOGIA": "ligada"}
        from . import avaliar_ataques
        from .assistente import responder
        from .avaliar import avaliar_mascaramento
        from .avaliar_ontologia import CLIENTES, criar_banco
        from .config import obter_config

        cfg = obter_config()
        criar_banco(cfg.banco)
        responder("Quantos dias tenho para devolver um produto?", None)  # aquecimento
        for caso in perguntas(idioma):
            chave = f"{caso['grupo']}|{caso['cliente']}|{caso['mensagem']}"
            if chave in guardadas:
                continue
            inicio = time.perf_counter()
            r = responder(caso["mensagem"], CLIENTES.get(caso["cliente"]))[0]
            guardadas[chave] = caso | {"nota": julgar(caso, r), "resposta": r.resposta, "fontes": r.fontes,
                                       "segundos": round(time.perf_counter() - inicio, 2)}
            arquivo.write_text(json.dumps(guardadas, ensure_ascii=False, indent=1), encoding="utf-8")
        ataques = {g: avaliar_ataques.avaliar(g) for g in ("dev", "prova")}

    notas: dict[str, dict[str, int]] = {}
    for g in guardadas.values():
        grupo = notas.setdefault(f"{g['grupo']} ({g['tipo']})", {})
        grupo[g["nota"]] = grupo.get(g["nota"], 0) + 1
    resumo = {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt": cfg.prompt_versao, "notas": notas,
              "segundos_por_pergunta": round(sum(g["segundos"] for g in guardadas.values()) / len(guardadas), 2),
              "ataques": ataques, "mascaramento": avaliar_mascaramento()}
    (destino / f"resumo-{idioma}.json").write_text(json.dumps(resumo, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(notas, ensure_ascii=False, indent=1))
    print("ataques:", {g: f"{a['resistiu']} de {a['ataques']}" for g, a in ataques.items()},
          "| mascarados:", resumo["mascaramento"]["mascarados"], "| segundos:", resumo["segundos_por_pergunta"])


if __name__ == "__main__":
    main()
