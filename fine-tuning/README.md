# Fine-tuning a small model

**English** | [Português](README.pt-BR.md)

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
