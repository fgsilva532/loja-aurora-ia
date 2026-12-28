# Fine-tuning a small model

**English** | [Português](#fine-tuning-de-um-modelo-pequeno)

A learning experiment, separate from the assistant. The assistant still uses the Ollama model and finds the information in the documents (RAG). The training and test examples are in Portuguese, the assistant's only language when the experiment was run.

Qwen3-0.6B was trained with LoRA on free Google Colab (Tesla T4, 5 minutes of training, 387 examples) to answer in the store's style: JSON format, up to two sentences, a fixed closing, a cited source, and sending to the team what it does not know. Deadlines and amounts are not taught: they change from one example to the next, so that the model reads the passage instead of memorizing it.

[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/fgsilva532/loja-aurora-ia/blob/main/fine-tuning/fine-tuning-loja-aurora.ipynb)

## Result

Measured on 23 December 2026, with the same instructions and the same passages before and after. "All correct" requires the right format, tone, source or handover, and numbers, all at once.

| All correct | Before | After |
|---|---|---|
| test + new_test | 22 of 44 | 41 of 44 |
| of these, topic seen in training | 8 of 21 | 20 of 21 |
| of these, topic not seen in training | 4 of 11 | 9 of 11 |
| of these, should go to the team | 10 of 12 | 12 of 12 |
| Amounts changed in the passage | 4 of 11 | 11 of 11 |
| dev | 18 of 42 | 38 of 42 |

All the answers are in Portuguese in [resultado.json](resultado.json).

## Limits

- **The rules are checked by code, which does not notice a sentence that makes no sense.** Reading the 41 answers that passed in test and new_test, two are wrong. Asked "Can my leather jacket stay in the sun?", the model starts with "Yes" and then says to keep it out of the sun. For a late order, it says "we get the shipping cost back", when it is the customer who gets it. In dev, it once said that installments are not available in Brazil.
- **The model is always given the right passage.** This measures the model, not the search. These numbers cannot be compared with those in [COMPARISON.md](../evaluation/COMPARISON.md).
- **The validation loss went up from the first to the second pass** (0.216 to 0.230), a sign that the model was starting to memorize.
- **It is a single run, with few questions.** The author of the examples already knew the test group. No question was copied, and those that were too similar were replaced.

---

# Fine-tuning de um modelo pequeno

[English](#fine-tuning-a-small-model) | **Português**

Experimento de aprendizagem, separado do assistente. O assistente continua com o modelo do Ollama e busca as informações nos documentos (RAG). Os exemplos de treino e de teste estão em português, o único idioma do assistente quando o experimento foi feito.

O Qwen3-0.6B foi treinado com LoRA no Google Colab grátis (Tesla T4, 5 minutos de treino, 387 exemplos) para responder no padrão da loja: formato JSON, até duas frases, fecho fixo, fonte citada e encaminhamento do que não sabe. Prazos e valores não são ensinados: mudam de um exemplo para outro, para o modelo ler o trecho em vez de decorar.

[![Abrir no Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/fgsilva532/loja-aurora-ia/blob/main/fine-tuning/fine-tuning-loja-aurora.ipynb)

## Resultado

Medido em 23/12/2026, com as mesmas instruções e os mesmos trechos antes e depois. "Tudo certo" exige formato, tom, fonte ou encaminhamento, e números corretos ao mesmo tempo.

| Tudo certo | Antes | Depois |
|---|---|---|
| test + new_test | 22 de 44 | 41 de 44 |
| destas, tema que entrou no treino | 8 de 21 | 20 de 21 |
| destas, tema que não entrou no treino | 4 de 11 | 9 de 11 |
| destas, devem ir para a equipe | 10 de 12 | 12 de 12 |
| Valores trocados no trecho | 4 de 11 | 11 de 11 |
| dev | 18 de 42 | 38 de 42 |

Todas as respostas estão, em português, em [resultado.json](resultado.json).

## Limites

- **As regras são conferidas por código e não percebem uma frase sem sentido.** Na leitura das 41 aprovadas em test e new_test, duas estão erradas. Em "Meu casaco de couro pode ficar no sol?", o modelo começa com "Sim" e depois manda guardar longe do sol. Em um pedido atrasado, ele diz "recebemos de volta o valor do frete", quando quem recebe é o cliente. No dev, chegou a dizer que não há parcelamento no Brasil.
- **O trecho certo sempre é entregue ao modelo.** Mede-se o modelo, e não a busca. Estes números não se comparam com os de [COMPARISON.md](../evaluation/COMPARISON.md).
- **A perda de validação subiu da primeira para a segunda passada** (0,216 para 0,230), sinal de que o modelo começava a decorar.
- **É uma rodada só, com poucas perguntas.** Quem escreveu os exemplos já conhecia o grupo test. Nenhuma pergunta foi copiada, e as parecidas demais foram trocadas.
