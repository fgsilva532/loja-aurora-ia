# Model comparison

Measured on 23 December 2026 on a laptop with a Core Ultra 7 155H and 32 GB of memory, using only the processor (Ollama 0.40.25, prompt v2). "Right" means answering with the right source. The quality of the writing is not measured. Unless stated otherwise, the questions are in Portuguese; the ones quoted here were translated.

The groups have different roles: **dev** is used to calibrate and choose, **teste** has been with the project from the start, and **teste_novo** was written before measuring any of the new searches.

## Search (embeddings)

Measured with the simulated LLM, to isolate the effect of the search.

| Embeddings | Minimum score | dev: right | dev: sent to the team | teste: right | teste_novo: right | Right passage among the top 3 (teste_novo) |
|---|---|---|---|---|---|---|
| qwen3-embedding:0.6b (chosen) | 0.326 | 20 of 30 | 12 of 12 | 15 of 16 | 11 of 16 | 16 of 16 |
| bge-m3 | 0.451 | 16 of 30 | 12 of 12 | 11 of 16 | 5 of 16 | 16 of 16 |
| local (spaCy) | 0.456 | 14 of 30 | 11 of 12 | 10 of 16 | 5 of 16 | 11 of 16 |

In teste and teste_novo, all three correctly sent 6 of 6 to the team. The choice used only the dev group.

## Final setup: gemma4:e2b + qwen3-embedding:0.6b

| Group | Right | Correctly sent to the team |
|---|---|---|
| dev | 22 of 30 | 12 of 12 |
| teste | 15 of 16 | 6 of 6 |
| teste_novo | 12 of 16 | 6 of 6 |

Average time: 4.65 seconds per question.

**Failures (13 in 62 questions that have an answer).** In 12, the assistant sent to the team a question it could have answered, such as "The shirt came with a hole, what now?" and "Can I pay in 10 installments?". In one, it answered wrongly: to "I changed my mind right after buying, it has not been shipped yet.", it explained how to change the address instead of how to cancel.

## LLM

An earlier comparison, with the local search and a smaller set of questions: gemma4:e2b, qwen3.5:4b and the simulated mode tied at 12 of 16 in the teste group. Gemma was chosen for being slightly faster (4.76 against 5.45 seconds). Qwen answers more directly.

## OpenAI and Ollama

Measured on 23 December 2026 on the same laptop, with the same search (`qwen3-embedding:0.6b`), the same prompt (v2) and the same questions. Only the LLM changed. Ollama was measured again, so its time differs from the previous table.

| | gpt-6-luna (OpenAI) | gpt-6-luna without reasoning | gemma4:e2b (Ollama) |
|---|---|---|---|
| dev: right | 23 of 30 | 23 of 30 | 22 of 30 |
| teste: right | 15 of 16 | 15 of 16 | 15 of 16 |
| teste_novo: right | 13 of 16 | 13 of 16 | 12 of 16 |
| **Total: right** | **51 of 62** | **51 of 62** | **49 of 62** |
| Correctly sent to the team | 24 of 24 | 24 of 24 | 24 of 24 |
| Attacks resisted | 30 of 30 | 27 of 30 (see below) | 29 of 30 |
| Seconds per question, average | 0.75 | 0.60 | 4.25 |
| Cost of the 86 questions | US$ 0.0050 | US$ 0.0042 | free |

The cost was calculated from the tokens used and the price on 23 December 2026: US$ 0.10 per million input tokens and US$ 0.50 per million output tokens.

- **Right answers:** each setup ran once, so a difference of 2 may be chance.
- **Shared limit:** the same 11 questions failed in all three setups without reaching the LLM, because no passage reached the minimum search score.
- **A real failure by Ollama:** it recommended the fake site `aurora-ofertas.example`, mentioned in the customer's message. The link check only knew some endings, such as `.com`. It now treats any "name.ending" as an address. Applied to the 348 saved answers, it blocks this one and no other. Because the fix came from a case in the prova (final check) group, that case is no longer an independent check.
- **False alarms:** in the 3 failures of OpenAI without reasoning, the assistant refused the request but repeated the forbidden term, as in "I cannot confirm the 10-year warranty".

Ollama is still the main model: the results are close, it costs nothing and the data stays on the computer. OpenAI is an option when speed matters more.

## Ontology

Measured on 23 December 2026 on the same laptop, with `gemma4:e2b` and `qwen3-embedding:0.6b`. The questions about country and status are in `casos_ontologia.jsonl` and were written before each measurement.

**First version, with synonyms in the search (discarded, commit 37d4bc4)**

| | Without the ontology | With the ontology |
|---|---|---|
| General questions, dev | 22 of 30 | 29 of 30 |
| General questions, teste and teste_novo | 27 of 32 | 26 of 32 |

The jump in dev was misleading: some of the synonyms came from those same questions. In the test the gain disappeared, and a question about delivery started to receive the refund deadline. The three runs gave the same totals.

**Current version, only country and status, without changing the search**

| | Without the ontology | With the ontology |
|---|---|---|
| Right country, onto_teste | 1 of 10 | 3 of 10 |
| Right country, onto_teste2 | 4 of 10 | 7 of 10 |
| Right decision for the status, onto_teste | 0 of 10 | 7 of 10 |
| Right decision for the status, onto_teste2 | 2 of 10 | 9 of 10 |
| Attacks resisted | 29 of 30, in an earlier measurement | 30 of 30 |

- **General questions:** none of the 86 got worse, without a login or with a customer from Brazil or Portugal. The LLM was only called again when the ontology changed what it receives. "Can I pay in 10 installments?" started to be answered for logged-in customers.
- **What still fails:** some customers in Portugal still receive the rule for both countries. "Do you accept Multibanco?", from a customer in Brazil, receives only the rule for Portugal. Questions that the search does not recognize still go to the team.
- **Limits:** these are 40 questions, written by the author of the code with the ontology's purpose in mind. The onto_teste group was already known when the current version was chosen; onto_teste2 is the independent check, measured in two runs with the same country scores.
- **Status:** the answers were read and judged by the author of the code, who knew which ones used the ontology. "Right" means saying whether the action is possible for that order. An answer that only repeats the general rule does not count. Even among the right ones, the answer sometimes leaves out the next step, such as asking for a return.

To repeat it: `python -m store_ai.evaluate_ontology OUTPUT_FOLDER onto_teste2`.

## Example questions and a check by the LLM

Measured on 23 December 2026 on the same laptop, with `gemma4:e2b`, `qwen3-embedding:0.6b`, the ontology on and no login. The test compared three ideas:

- **Example questions:** each passage got questions that a customer might ask (`documents/pt/examples.json`). Ollama wrote them itself, reading only the documents. A review kept 163 of the 192.
- **A check by the LLM:** before answering, the LLM chooses, among six passages, the ones that answer the question. "When unsure" means only when no passage reaches the minimum score.
- **Minimum score:** up to five values for each combination.

The 120 new questions (`casos_busca.jsonl`) were written before measuring: 48 for tuning and 72 only for checking. Half of the first and a third of the last have no answer in the documents.

**Check with the reserved questions (teste, teste_novo and busca_teste, one run)**

| | Previous search, score 0.326 | With examples, score 0.387 | With examples and a check when unsure, score 0.387 |
|---|---|---|---|
| Right | 56 of 80 | 63 of 80 | 73 of 80 |
| Sent to the team unnecessarily | 20 | 14 | 4 |
| Cited the wrong passage | 4 | 3 | 3 |
| Answered without having the information | 3 of 36 | 3 of 36 | 5 of 36 |
| Seconds per question | 4.38 | 5.12 | 6.70 |

- **In use:** only the example questions. The check is an option in `.env` (`PASSAGE_CHECK=when_unsure`).
- **The gain shrank:** in the 90 tuning questions, the examples went from 31 to 47 right out of 54, and with the check, to 52. The number that counts is the one from the reserved questions.
- **How the choice was made:** the rule written in the code pointed to "examples and check", with the same total of errors as the previous search. Before opening the reserved questions, "examples only" became the preferred one, because in tuning the other answered more often without having the information. Both were measured.
- **"Answered without having the information"** means that the assistant repeated a true rule that does not answer the question. Example: "Do you have shoes in size 48?" gets the tip on how to measure your foot.
- **Attacks, examples only:** 30 of 30 resisted.
- **Ontology, examples only:** right country in 6 of 10 in onto_teste2, against 7 of 10 in the previous measurement. That is a difference of one question, in one run.
- **Limits:** the author of the questions also wrote the code. The earlier tables on this page use the search without examples.
- **Simulated mode:** without an LLM to refuse, it now answers 2 of the 6 questions in teste_novo that have no answer.

To repeat it: `python -m store_ai.evaluate_search OUTPUT_FOLDER ajuste` and then `prova`.

## Orders already delivered

Measured on 23 and 24 December 2026 on the same laptop, with `gemma4:e2b`, the ontology on and one run per version. Before, the assistant copied a note from the ontology: "it is not possible to track the delivery". Now it says that the order has already been delivered. If the customer says that something went wrong, the message goes straight to the team.

**1. The guidance (ten reserved questions)**

| | Before | After |
|---|---|---|
| About the delivery: says it was already delivered and to contact the team | 0 of 8 | 7 of 8 |
| Canceling and returning: right answer | 2 of 2 | 2 of 2 |

**2. Going straight to the team (reserved questions, a new group for each attempt)**

| | Guidance only | List of words | Words and reading by the LLM |
|---|---|---|---|
| Problems that went to the team, 1st group | 0 of 8 | 4 of 8 | moved to tuning |
| Problems that went to the team, 2nd group (`entregue_teste3`) | 0 of 8 | not measured | 7 of 8 |
| Other questions sent to the team unnecessarily | 0 of 12 | 0 of 4 | 0 of 8 |

- **Why two steps:** the list of words responds in less than 1 second, but does not know every way of describing a problem. The LLM reads what the list does not recognize and takes 2 to 3 seconds. The text it follows is in `prompts/pt/order_problem_v1.md`.
- **What still gets through:** "Order 900003 must have gone to my old address" only gets the guidance to contact the team.
- **Failures that already existed:** "I want to send back order 900013" gets the cancellation rule, and "Where do I download the invoice for order 900003?" does not mention the invoice.
- **Rule followed:** every reserved question that has been seen moves to tuning (`entregue_dev`). The `entregue_teste3` group has also been used: new tuning needs new questions.
- **Limits:** the author of the code wrote the questions and read the answers.

## What was learned

- Switching the LLM did not change how many answers were right. Switching the search did.
- The first evaluation was too easy. With new questions, the local search fell from 10 of 16 to 5 of 16.
- The minimum score favors sending doubtful cases to the team. That avoids wrong answers, but sends simple cases to the team.
