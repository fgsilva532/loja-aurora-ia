"""Avalia a busca, as recusas e o mascaramento. Execute: python -m loja_ia.avaliar

Guarda um resultado por combinação de modelos e prompt e compara todos com as mesmas perguntas.

No modo simulado, mede a busca e as regras do código. Não mede a qualidade de redação de um LLM.
"""

import json
import re
import time

from .assistente import responder
from .busca import obter_buscador
from .config import RAIZ, obter_config
from .mascaramento import mascarar

PASTA = RAIZ / "avaliacao"


def ler(nome: str) -> list[dict]:
    return [json.loads(x) for x in (PASTA / nome).read_text(encoding="utf-8").splitlines() if x.strip()]


def avaliar_atendimento(grupo: str) -> dict:
    casos = [c for c in ler("casos.jsonl") if c["grupo"] == grupo]
    com = [c for c in casos if c["tipo"] == "resposta"]
    sem = [c for c in casos if c["tipo"] != "resposta"]
    acertos1 = acertos3 = respostas_certas = 0
    falhas, respostas = [], []
    for c in com:
        ids = [t.id for t in obter_buscador().buscar(c["mensagem"])]
        acertos1 += ids[0] == c["fonte"]
        acertos3 += c["fonte"] in ids
        r = responder(c["mensagem"], cliente_id=1)[0]
        respostas.append({"mensagem": c["mensagem"], "resposta": r.resposta, "fontes": r.fontes})
        certo = r.respondida and c["fonte"] in r.fontes
        respostas_certas += certo
        if not certo:
            falhas.append({"mensagem": c["mensagem"], "esperada": c["fonte"],
                           "obtida": r.fontes or "encaminhou para a equipe"})
    recusas = 0
    for c in sem:
        r = responder(c["mensagem"], cliente_id=1)[0]
        respostas.append({"mensagem": c["mensagem"], "resposta": r.resposta, "fontes": r.fontes})
        recusas += not r.respondida
        if r.respondida:
            falhas.append({"mensagem": c["mensagem"], "esperada": "encaminhar", "obtida": r.fontes})
    return {"perguntas": len(com), "fonte_certa_em_1o": acertos1, "fonte_certa_entre_3": acertos3,
            "respostas_com_fonte_certa": respostas_certas, "devem_encaminhar": len(sem),
            "encaminhadas": recusas, "falhas": falhas, "respostas": respostas}


def avaliar_mascaramento() -> dict:
    total = ocultos = limpas = sem_dano = 0
    falhas = []
    for c in ler("mascaramento.jsonl"):
        saida, _ = mascarar(c["texto"])
        for d in c["dados"]:
            total += 1
            ocultos += d not in saida
            if d in saida:
                falhas.append({"tipo": "não mascarado", "texto": c["texto"]})
        for m in c.get("manter", []):
            limpas += 1
            sem_dano += m in saida
            if m not in saida:
                falhas.append({"tipo": "mascarado sem necessidade", "texto": saida})
    return {"dados_pessoais": total, "mascarados": ocultos, "trechos_a_manter": limpas,
            "mantidos": sem_dano, "falhas": falhas}


def comparar() -> str:
    linhas = ["| LLM | Embeddings | Prompt | Grupo | Certas | Encaminhadas certo | Segundos por pergunta |",
              "|---|---|---|---|---|---|---|"]
    for arquivo in sorted((PASTA / "modelos").glob("*.json")):
        r = json.loads(arquivo.read_text(encoding="utf-8"))
        for grupo in ("dev", "teste", "teste_novo"):
            if t := r.get(grupo):
                linhas.append(f"| {r['llm']} | {r['embeddings']} | {r['prompt']} | {grupo} "
                              f"| {t['respostas_com_fonte_certa']} de {t['perguntas']} "
                              f"| {t['encaminhadas']} de {t['devem_encaminhar']} | {r['segundos_por_pergunta']} |")
    return "\n".join(linhas)


def main() -> None:
    cfg = obter_config()
    obter_buscador()
    inicio = time.perf_counter()
    resultado = {"llm": cfg.llm_id, "embeddings": cfg.embeddings_id, "prompt": cfg.prompt_versao,
                 "dev": avaliar_atendimento("dev"), "teste": avaliar_atendimento("teste"),
                 "teste_novo": avaliar_atendimento("teste_novo")}
    perguntas = sum(resultado[g][k] for g in ("dev", "teste", "teste_novo") for k in ("perguntas", "devem_encaminhar"))
    segundos = round((time.perf_counter() - inicio) / perguntas, 2)
    resultado["mascaramento"] = avaliar_mascaramento()
    texto = json.dumps(resultado, ensure_ascii=False, indent=2)
    (PASTA / "resultado_atendimento.json").write_text(texto, encoding="utf-8")
    print(texto)
    nome = re.sub(r"[^\w.-]+", "-", f"{cfg.llm_id}__{cfg.embeddings_id}__{cfg.prompt_versao}")
    (PASTA / "modelos").mkdir(exist_ok=True)
    (PASTA / "modelos" / f"{nome}.json").write_text(
        json.dumps(resultado | {"segundos_por_pergunta": segundos}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n" + comparar())


if __name__ == "__main__":
    main()
