"""Barra uma versão que responde pior do que a última avaliação guardada. Usado no GitHub, no modo simulado.

Trocar o prompt, os documentos ou a busca também é uma mudança, mesmo que nenhum teste de código falhe.
"""

import json
import sys

from store_ai.evaluate import FOLDER, evaluate_support, evaluate_masking

MEDIDAS = ("respostas_com_fonte_certa", "encaminhadas")


def comparar(antes: dict, agora: dict) -> list[str]:
    """Devolve as medidas que pioraram."""
    pares = [(g, m) for g in ("dev", "teste", "teste_novo") for m in MEDIDAS] + [("mascaramento", "mascarados")]
    for grupo, medida in pares:
        print(f"{grupo:13} {medida:26} antes {antes[grupo][medida]:3}  agora {agora[grupo][medida]:3}")
    return [f"{g}: {m}" for g, m in pares if agora[g][m] < antes[g][m]]


def main() -> int:
    piores = []
    for idioma, pasta in (("pt", FOLDER), ("en", FOLDER / "en")):
        print(f"Idioma: {idioma}")
        antes = json.loads((pasta / "resultado_atendimento.json").read_text(encoding="utf-8"))
        agora = {g: evaluate_support(g, idioma) for g in ("dev", "teste", "teste_novo")}
        piores += [f"{idioma}: {p}" for p in comparar(antes, agora | {"mascaramento": evaluate_masking(idioma)})]
    print("Piorou em: " + ", ".join(piores) if piores else "Nenhuma medida piorou.")
    return 1 if piores else 0


if __name__ == "__main__":
    sys.exit(main())
