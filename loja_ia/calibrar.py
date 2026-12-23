"""Escolhe a nota mínima da busca para o modelo de embeddings ativo. Execute: python -m loja_ia.calibrar

Usa só o grupo "dev" da avaliação; o grupo "teste" fica reservado para medir o resultado.
"""

import json

from .avaliar import ler
from .busca import NOTAS_MINIMAS, Buscador, obter_buscador
from .config import obter_config


def escolher_nota(buscador: Buscador, casos: list[dict]) -> float:
    pontos = []
    for c in casos:
        melhor = buscador.buscar(c["mensagem"], k=1)[0]
        # Responder só é certo se o primeiro trecho for o esperado.
        pontos.append((melhor.nota, melhor.id == c.get("fonte")))
    notas = sorted({n for n, _ in pontos})
    # Os cortes ficam no meio de duas notas vizinhas; em empate, vale o mais cauteloso.
    cortes = [(a + b) / 2 for a, b in zip(notas, notas[1:])]

    def acertos(corte: float) -> int:
        return sum(certo if nota >= corte else not certo for nota, certo in pontos)

    return round(max(cortes, key=lambda c: (acertos(c), c)), 3)


def main() -> None:
    modelo = obter_config().embeddings_id
    nota = escolher_nota(obter_buscador(), [c for c in ler("casos.jsonl") if c["grupo"] == "dev"])
    notas = json.loads(NOTAS_MINIMAS.read_text(encoding="utf-8"))
    anterior = notas.get(modelo)
    notas[modelo] = nota
    NOTAS_MINIMAS.write_text(json.dumps(notas, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{modelo}: nota mínima {nota} (antes: {anterior})")


if __name__ == "__main__":
    main()
