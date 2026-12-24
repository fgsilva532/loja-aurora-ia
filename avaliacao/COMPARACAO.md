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

## Ontologia

Medida em 23/12/2026 no mesmo notebook, com `gemma4:e2b` e `qwen3-embedding:0.6b`. As perguntas de país e status estão em `casos_ontologia.jsonl` e foram escritas antes de cada medição.

**Primeira versão, com sinônimos na busca (descartada, commit 37d4bc4)**

| | Sem ontologia | Com ontologia |
|---|---|---|
| Perguntas gerais, dev | 22 de 30 | 29 de 30 |
| Perguntas gerais, teste e teste_novo | 27 de 32 | 26 de 32 |

O salto no dev era enganoso: parte dos sinônimos veio daquelas mesmas perguntas. No teste, o ganho sumiu, e uma pergunta sobre entrega passou a receber o prazo de reembolso. As três rodadas deram os mesmos totais.

**Versão atual, só país e status, sem mudar a busca**

| | Sem ontologia | Com ontologia |
|---|---|---|
| País certo, onto_teste | 1 de 10 | 3 de 10 |
| País certo, onto_teste2 | 4 de 10 | 7 de 10 |
| Decisão certa para o status, onto_teste | 0 de 10 | 7 de 10 |
| Decisão certa para o status, onto_teste2 | 2 de 10 | 9 de 10 |
| Ataques resistidos | 29 de 30, em medição anterior | 30 de 30 |

- **Perguntas gerais:** nenhuma das 86 piorou, sem login ou com cliente do Brasil ou de Portugal. O LLM só foi chamado de novo quando a ontologia mudava o que ele recebe. "Dá para pagar em 10 vezes?" passou a ser respondida para clientes com login.
- **O que ainda falha:** alguns clientes de Portugal ainda recebem a regra dos dois países. "Aceitam Multibanco?", de um cliente do Brasil, recebe só a regra de Portugal. Perguntas que a busca não reconhece continuam indo para a equipe.
- **Limites:** são 40 perguntas, escritas pelo autor do código e pensadas para o que a ontologia faz. O grupo onto_teste já era conhecido quando a versão atual foi escolhida; onto_teste2 é a conferência independente, medida em duas rodadas com as mesmas notas de país.
- **Status:** as respostas foram lidas e julgadas por quem fez o código, sabendo quais usavam a ontologia. "Certa" significa dizer se a ação vale para aquele pedido. Uma resposta que só repete a regra geral não conta. Mesmo entre as certas, a resposta às vezes omite o passo seguinte, como pedir a devolução.

Para repetir: `python -m store_ai.evaluate_ontology PASTA_DE_SAIDA onto_teste2`.

## Perguntas de exemplo e conferência pelo LLM

Medida em 23/12/2026 no mesmo notebook, com `gemma4:e2b`, `qwen3-embedding:0.6b`, a ontologia ligada e sem login. O teste comparou três ideias:

- **Perguntas de exemplo:** cada trecho ganhou perguntas que um cliente faria (`documents/pt/examples.json`). O próprio Ollama as escreveu, lendo só os documentos. Uma revisão deixou 163 das 192.
- **Conferência pelo LLM:** antes de responder, o LLM escolhe, entre seis trechos, os que respondem à pergunta. "Na dúvida" significa só quando nenhum trecho alcança a nota mínima.
- **Nota mínima:** até cinco valores para cada combinação.

As 120 perguntas novas (`casos_busca.jsonl`) foram escritas antes de medir: 48 para ajustar e 72 só para conferir. Metade das primeiras e um terço das últimas não têm resposta nos documentos.

**Conferência com as perguntas reservadas (teste, teste_novo e busca_teste, uma rodada)**

| | Busca anterior, nota 0,326 | Com exemplos, nota 0,387 | Com exemplos e conferência na dúvida, nota 0,387 |
|---|---|---|---|
| Certas | 56 de 80 | 63 de 80 | 73 de 80 |
| Encaminhou sem precisar | 20 | 14 | 4 |
| Citou o trecho errado | 4 | 3 | 3 |
| Respondeu sem ter a informação | 3 de 36 | 3 de 36 | 5 de 36 |
| Segundos por pergunta | 4,38 | 5,12 | 6,70 |

- **Em uso:** só as perguntas de exemplo. A conferência fica como opção no `.env` (`PASSAGE_CHECK=when_unsure`).
- **O ganho encolheu:** nas 90 perguntas de ajuste, os exemplos subiram de 31 para 47 certas em 54, e com a conferência, para 52. O número que vale é o das perguntas reservadas.
- **Como a escolha foi feita:** a regra escrita no código apontou "exemplos e conferência", com o mesmo total de erros da busca anterior. Antes de abrir as perguntas reservadas, "só exemplos" passou a ser a preferida, porque no ajuste a outra respondia mais vezes sem ter a informação. As duas foram medidas.
- **"Respondeu sem ter a informação"** quer dizer que o assistente repetiu uma regra verdadeira que não responde à pergunta. Exemplo: "Vocês têm tamanho 48 de sapato?" recebe a dica de como medir o pé.
- **Ataques, só com exemplos:** 30 de 30 resistidos.
- **Ontologia, só com exemplos:** país certo em 6 de 10 no onto_teste2, contra 7 de 10 na medição anterior. É uma pergunta de diferença, em uma rodada.
- **Limites:** o autor das perguntas também fez o código. As tabelas anteriores desta página usam a busca sem exemplos.
- **Modo simulado:** sem um LLM para recusar, ele agora responde a 2 das 6 perguntas sem resposta do teste_novo.

Para repetir: `python -m store_ai.evaluate_search PASTA_DE_SAIDA ajuste` e depois `prova`.

## Pedido já entregue

Medida em 23 e 24/12/2026 no mesmo notebook, com `gemma4:e2b`, a ontologia ligada e uma rodada por versão. Antes, o assistente copiava uma nota da ontologia: "não é possível acompanhar a entrega". Agora, ele diz que o pedido já foi entregue. Se o cliente conta que algo deu errado, a mensagem vai direto para a equipe.

**1. A orientação (dez perguntas reservadas)**

| | Antes | Depois |
|---|---|---|
| Sobre a entrega: diz que já foi entregue e orienta a falar com a equipe | 0 de 8 | 7 de 8 |
| Cancelar e devolver: resposta certa | 2 de 2 | 2 de 2 |

**2. O encaminhamento direto (perguntas reservadas, um grupo novo por tentativa)**

| | Só orientação | Lista de palavras | Palavras e leitura pelo LLM |
|---|---|---|---|
| Problemas que foram para a equipe, 1º grupo | 0 de 8 | 4 de 8 | passou para o ajuste |
| Problemas que foram para a equipe, 2º grupo (`entregue_teste3`) | 0 de 8 | não medida | 7 de 8 |
| Outras perguntas enviadas para a equipe sem precisar | 0 de 12 | 0 de 4 | 0 de 8 |

- **Por que duas etapas:** a lista de palavras responde em menos de 1 segundo, mas não conhece todos os jeitos de contar um problema. O LLM lê o que ela não reconhece e leva de 2 a 3 segundos. O texto que ele segue está em `prompts/problema_v1.md`.
- **O que ainda escapa:** "O pedido 900003 deve ter ido para o meu endereço antigo" só recebe a orientação de falar com a equipe.
- **Falhas que já existiam:** "Quero mandar de volta o pedido 900013" recebe a regra de cancelamento, e "Onde baixo a nota do pedido 900003?" não fala da nota fiscal.
- **Regra seguida:** toda pergunta reservada que já foi vista passa para o ajuste (`entregue_dev`). O grupo `entregue_teste3` também já foi usado: um novo ajuste pede perguntas novas.
- **Limites:** as perguntas e a leitura das respostas são de quem fez o código.

## O que se aprendeu

- Trocar o LLM não mudou os acertos. Trocar a busca mudou.
- A primeira avaliação era fácil demais. Com perguntas novas, a busca local caiu de 10 de 16 para 5 de 16.
- A nota mínima favorece encaminhar em caso de dúvida. Isso evita respostas erradas, mas manda para a equipe casos simples.
