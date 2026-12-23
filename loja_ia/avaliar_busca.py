"""Compara jeitos de buscar os trechos. Execute: python -m loja_ia.avaliar_busca PASTA_DE_SAIDA ajuste|prova

"ajuste" usa só dev e busca_dev: mede as variantes, com várias notas mínimas, e aplica a regra de escolha.
"prova" mede a atual e as finalistas nos grupos reservados. Não muda o .env nem o banco do projeto.
Regra de escolha: mais respostas certas, sem passar dos erros da busca atual; em empate, a mais rápida.
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

AJUSTE, PROVA = ("dev", "busca_dev"), ("teste", "teste_novo", "busca_teste")
# Nome: (usa perguntas de exemplo, conferência pelo LLM)
VARIANTES = {"atual": (False, "desligada"), "exemplos": (True, "desligada"),
             "conferência sempre": (False, "sempre"), "conferência na dúvida": (False, "duvida"),
             "exemplos + conferência sempre": (True, "sempre"), "exemplos + conferência na dúvida": (True, "duvida")}

# Definidas depois do ajuste e antes da prova. "adotada" vem primeiro na decisão: no ajuste, foi a única das duas
# que também não respondeu mais vezes sem ter a informação (2, contra 3 da atual e 4 da mais certeira).
FINALISTAS = {"atual": ("atual", 0.326), "adotada": ("exemplos", 0.387),
              "mais certeira no ajuste": ("exemplos + conferência na dúvida", 0.387)}


class Memoria:
    """Guarda cada resposta do LLM com o tempo que levou, para não repetir a mesma chamada."""

    def __init__(self, arquivo: Path, consultar) -> None:
        self.arquivo, self.original = arquivo, consultar
        self.dados = json.loads(arquivo.read_text(encoding="utf-8")) if arquivo.exists() else {}
        self.segundos = 0.0

    def consultar(self, mensagens: list, esquema: type):
        chave = json.dumps([esquema.__name__, *(m.content for m in mensagens)], ensure_ascii=False)
        if chave not in self.dados:
            inicio = time.perf_counter()
            saida, tokens = self.original(mensagens, esquema)
            self.dados[chave] = {"saida": saida.model_dump() if saida else None, "tokens": tokens,
                                 "segundos": time.perf_counter() - inicio}
            self.arquivo.write_text(json.dumps(self.dados, ensure_ascii=False), encoding="utf-8")
        d = self.dados[chave]
        self.segundos += d["segundos"]
        return esquema.model_validate(d["saida"]) if d["saida"] else None, d["tokens"]


def medir(casos: list[dict], memoria: Memoria) -> dict:
    from .assistente import responder

    itens = []
    for c in casos:
        antes = memoria.segundos
        r = responder(c["mensagem"], None)[0]
        if not r.respondida:
            nota = "encaminhou certo" if c["tipo"] != "resposta" else "encaminhou sem precisar"
        elif c["tipo"] != "resposta":
            nota = "respondeu sem ter a informação"
        else:
            nota = "certa" if c["fonte"] in r.fontes else "fonte errada"
        itens.append(c | {"nota": nota, "resposta": r.resposta, "fontes": r.fontes,
                          "segundos": round(memoria.segundos - antes, 2)})
    conta = {n: sum(i["nota"] == n for i in itens) for n in
             ("certa", "fonte errada", "encaminhou sem precisar", "encaminhou certo", "respondeu sem ter a informação")}
    return conta | {"erros": conta["fonte errada"] + conta["respondeu sem ter a informação"],
                    "segundos": round(float(np.mean([i["segundos"] for i in itens])), 2), "itens": itens}


def resumo(r: dict) -> str:
    return " | ".join(f"{k}: {v}" for k, v in r.items() if k != "itens")


def main() -> None:
    destino, etapa = Path(sys.argv[1]), sys.argv[2]
    destino.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as pasta:
        os.environ["BANCO"] = str(Path(pasta) / "loja.db")
        os.environ["PEDIDOS_ORIGEM"] = "banco"  # os pedidos inventados estão neste banco
        from . import assistente
        from .avaliar import ler
        from .avaliar_ontologia import criar_banco
        from .busca import Buscador, carregar_exemplos, carregar_nota_minima, carregar_trechos
        from .config import obter_config

        cfg = obter_config()
        criar_banco(cfg.banco)
        memoria = Memoria(destino / "memoria.json", assistente.consultar)
        assistente.consultar = memoria.consultar
        buscadores = {com: Buscador(carregar_trechos(), exemplos=carregar_exemplos() if com else None)
                      for com in (False, True)}
        todos = ler("casos.jsonl") + ler("casos_busca.jsonl")
        minima_atual = carregar_nota_minima(cfg.embeddings_id)
        print(cfg.llm_id, cfg.embeddings_id, "ontologia", cfg.ontologia, "nota mínima", minima_atual, flush=True)

        def usar(variante: str, minima: float) -> None:
            com, cfg.conferencia = VARIANTES[variante]
            assistente.obter_buscador = lambda: buscadores[com]
            assistente.carregar_nota_minima = lambda _: minima

        if etapa == "ajuste":
            casos = [c for c in todos if c["grupo"] in AJUSTE]
            resultados = []
            for variante, (com, conferencia) in VARIANTES.items():
                melhores = [buscadores[com].buscar(c["mensagem"], k=1)[0].nota for c in casos]
                # Com a conferência sempre ligada, a nota mínima não é usada.
                minimas = [minima_atual] if conferencia == "sempre" else sorted(
                    {minima_atual, *(round(float(q), 3) for q in np.quantile(melhores, (0.15, 0.3, 0.45, 0.6)))})
                for minima in minimas:
                    usar(variante, minima)
                    r = medir(casos, memoria)
                    resultados.append({"variante": variante, "minima": minima} | r)
                    print(f"{variante} @ {minima} -> {resumo(r)}", flush=True)
            limite = next(r["erros"] for r in resultados if r["variante"] == "atual" and r["minima"] == minima_atual)
            escolha = max((r for r in resultados if r["erros"] <= limite), key=lambda r: (r["certa"], -r["segundos"]))
            print("ESCOLHA:", escolha["variante"], "@", escolha["minima"], flush=True)
            saida = {"escolha": {k: escolha[k] for k in ("variante", "minima")}, "resultados": resultados}
        else:
            saida = {"finalistas": FINALISTAS}
            for nome, (variante, minima) in FINALISTAS.items():
                usar(variante, minima)
                saida[nome] = {}
                for grupo in PROVA:
                    saida[nome][grupo] = r = medir([c for c in todos if c["grupo"] == grupo], memoria)
                    print(f"{nome} | {grupo} -> {resumo(r)}", flush=True)
    (destino / f"{etapa}.json").write_text(json.dumps(saida, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
