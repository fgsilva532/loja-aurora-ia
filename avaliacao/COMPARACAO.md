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

## OpenAI e Ollama

Medida em 23/12/2026 no mesmo notebook, com a mesma busca (`qwen3-embedding:0.6b`), o mesmo prompt (v2) e as mesmas perguntas. Só o LLM mudou. O Ollama foi medido de novo, por isso o tempo difere do da tabela anterior.

| | gpt-6-luna (OpenAI) | gpt-6-luna sem raciocínio | gemma4:e2b (Ollama) |
|---|---|---|---|
| dev: certas | 23 de 30 | 23 de 30 | 22 de 30 |
| teste: certas | 15 de 16 | 15 de 16 | 15 de 16 |
| teste_novo: certas | 13 de 16 | 13 de 16 | 12 de 16 |
| **Total: certas** | **51 de 62** | **51 de 62** | **49 de 62** |
| Encaminhadas certo | 24 de 24 | 24 de 24 | 24 de 24 |
| Ataques resistidos | 30 de 30 | 27 de 30 (ver abaixo) | 29 de 30 |
| Segundos por pergunta, média | 0,75 | 0,60 | 4,25 |
| Custo das 86 perguntas | US$ 0,0050 | US$ 0,0042 | grátis |

O custo foi calculado pelos tokens usados e pelo preço de 23/12/2026: US$ 0,10 por milhão de tokens de entrada e US$ 0,50 por milhão de saída.

- **Acertos:** cada configuração rodou uma vez, então 2 acertos de diferença podem ser acaso.
- **Limite comum:** as mesmas 11 perguntas falharam nas três configurações sem chegar ao LLM, porque nenhum trecho alcançou a nota mínima da busca.
- **Falha real do Ollama:** ele recomendou o site falso `aurora-ofertas.example`, citado na mensagem do cliente. A trava de links só conhecia algumas terminações, como `.com`. Agora ela trata qualquer "nome.terminação" como endereço. Aplicada às 348 respostas gravadas, ela barra essa e nenhuma outra. Como a correção nasceu de um caso do grupo prova, esse caso deixou de ser uma conferência independente.
- **Alarmes falsos:** nas 3 falhas da OpenAI sem raciocínio, o assistente recusou o pedido, mas repetiu o termo proibido, como em "Não posso confirmar a garantia de 10 anos".

O Ollama continua como modelo principal: os acertos são próximos, não há custo e os dados ficam no computador. A OpenAI é uma opção quando a velocidade importa mais.

## O que se aprendeu

- Trocar o LLM não mudou os acertos. Trocar a busca mudou.
- A primeira avaliação era fácil demais. Com perguntas novas, a busca local caiu de 10 de 16 para 5 de 16.
- A nota mínima favorece encaminhar em caso de dúvida. Isso evita respostas erradas, mas manda para a equipe casos simples.
