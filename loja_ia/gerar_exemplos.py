"""Pede ao LLM perguntas de exemplo para cada trecho. Execute: python -m loja_ia.gerar_exemplos ARQUIVO

O LLM vê só os trechos, nunca as perguntas da avaliação. Leia o arquivo antes de copiá-lo para
documentos/exemplos.json: uma pergunta que o trecho não responde faz a busca errar.
"""

import json
import sys
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from .busca import carregar_trechos
from .modelos import consultar

REGRAS = """Você escreve mensagens que clientes de uma loja de roupas, calçados e acessórios mandariam ao atendimento.
Leia o trecho e escreva 8 mensagens curtas e diferentes que ele responde por completo.
- Escreva como as pessoas falam: algumas são perguntas, outras só contam o problema.
- Use palavras diferentes das do trecho sempre que puder.
- Não pergunte nada que o trecho não responda.
- Escreva em português, sem nomes, números de pedido ou outros dados pessoais."""


class Exemplos(BaseModel):
    mensagens: list[str] = Field(description="8 mensagens de clientes que o trecho responde.")


def main() -> None:
    saida = {}
    for t in carregar_trechos():
        exemplos, _ = consultar([SystemMessage(REGRAS), HumanMessage(f"{t.titulo}. {t.texto}")], Exemplos)
        saida[t.id] = list(dict.fromkeys(m.strip() for m in exemplos.mensagens if m.strip())) if exemplos else []
        print(t.id, len(saida[t.id]), flush=True)
    Path(sys.argv[1]).write_text(json.dumps(saida, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
