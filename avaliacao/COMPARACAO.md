# Comparação de modelos

Medida em 23/12/2026 em um notebook com Core Ultra 7 155H e 32 GB de memória, só com o processador (Ollama 0.40.25, prompt v2). "Certa" significa responder citando a fonte certa. A redação não é medida.

Os grupos têm papéis diferentes: **dev** serve para calibrar e escolher, **teste** acompanha o projeto desde o início e **teste_novo** foi escrito antes de medir qualquer uma das buscas novas.

## Busca (embeddings)

Medida com o LLM simulado, para isolar o efeito da busca.

| Embeddings | Nota mínima | dev: certas | dev: encaminhadas | teste: certas | teste_novo: certas | Trecho certo entre os 3 (teste_novo) |
|---|---|---|---|---|---|---|
| qwen3-embedding:0.6b (escolhido) | 0,326 | 20 de 30 | 12 de 12 | 15 de 16 | 11 de 16 | 16 de 16 |
| bge-m3 | 0,451 | 16 de 30 | 12 de 12 | 11 de 16 | 5 de 16 | 16 de 16 |
| local (spaCy) | 0,456 | 14 de 30 | 11 de 12 | 10 de 16 | 5 de 16 | 11 de 16 |

Em teste e teste_novo, as três encaminharam corretamente 6 de 6. A escolha usou só o grupo dev.

## Configuração final: gemma4:e2b + qwen3-embedding:0.6b

| Grupo | Certas | Encaminhadas certo |
|---|---|---|
| dev | 22 de 30 | 12 de 12 |
| teste | 15 de 16 | 6 de 6 |
| teste_novo | 12 de 16 | 6 de 6 |

Tempo médio: 4,65 segundos por pergunta.

**Falhas (13 em 62 perguntas com resposta).** Em 12, o assistente encaminhou para a equipe uma pergunta que poderia responder, como "A camisa veio com um furo, e agora?" e "Dá para pagar em 10 vezes?". Em uma, respondeu errado: em "Mudei de ideia logo depois de comprar, ainda não foi enviado.", explicou como alterar o endereço em vez de como cancelar.

## LLM

Comparação anterior, com a busca local e um conjunto menor de perguntas: gemma4:e2b, qwen3.5:4b e o modo simulado empataram em 12 de 16 no grupo teste. O Gemma foi escolhido por ser um pouco mais rápido (4,76 contra 5,45 segundos). O Qwen responde de forma mais direta.

## O que se aprendeu

- Trocar o LLM não mudou os acertos. Trocar a busca mudou.
- A primeira avaliação era fácil demais. Com perguntas novas, a busca local caiu de 10 de 16 para 5 de 16.
- A nota mínima favorece encaminhar em caso de dúvida. Isso evita respostas erradas, mas manda para a equipe casos simples.
