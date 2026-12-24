"""Asks the LLM for example questions for each passage. Run: python -m store_ai.generate_examples FILE

The LLM only sees the passages, never the evaluation questions. Read the file before copying it to
documents/pt/examples.json: a question the passage does not answer makes the search go wrong.
The English examples are a translation of the Portuguese ones.
"""

import json
import sys
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from .search import load_passages
from .models import ask

RULES = """Você escreve mensagens que clientes de uma loja de roupas, calçados e acessórios mandariam ao atendimento.
Leia o trecho e escreva 8 mensagens curtas e diferentes que ele responde por completo.
- Escreva como as pessoas falam: algumas são perguntas, outras só contam o problema.
- Use palavras diferentes das do trecho sempre que puder.
- Não pergunte nada que o trecho não responda.
- Escreva em português, sem nomes, números de pedido ou outros dados pessoais."""


class Examples(BaseModel):
    mensagens: list[str] = Field(description="8 mensagens de clientes que o trecho responde.")


def main() -> None:
    output = {}
    for t in load_passages("pt"):
        exemplos, _ = ask([SystemMessage(RULES), HumanMessage(f"{t.title}. {t.text}")], Examples)
        output[t.id] = list(dict.fromkeys(m.strip() for m in exemplos.mensagens if m.strip())) if exemplos else []
        print(t.id, len(output[t.id]), flush=True)
    Path(sys.argv[1]).write_text(json.dumps(output, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
