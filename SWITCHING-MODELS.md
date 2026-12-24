# How to switch models

The model is chosen in the `.env` file. The code does not change. The commands below are for PowerShell and use the WSL installation in `C:\loja-ia`.

## Basic switch

Example: going from Gemma to Qwen, already installed with `ollama pull qwen3.5:4b`.

1. Open the settings: `notepad C:\loja-ia\.env`
2. Change `LLM_MODEL=gemma4:e2b` to `LLM_MODEL=qwen3.5:4b` and save.
3. Close the API and n8n windows and start them again.
4. Check `GET /models` at http://localhost:8000/docs, with the reports key. It should show `ollama:qwen3.5:4b`.

To go back, repeat the steps with the previous name.

## Installing another Ollama model

Choose a model at https://ollama.com/library. On a laptop without a graphics card, prefer models up to about 5 GB.

```powershell
wsl -d Ubuntu-24.04 -- ollama pull MODEL-NAME
wsl -d Ubuntu-24.04 -- ollama list
```

Then use the name in `LLM_MODEL`. To delete a model and free up space: `wsl -d Ubuntu-24.04 -- ollama rm MODEL-NAME`.

## Evaluate before adopting

After changing `.env`, ask the new model the same questions:

```powershell
wsl -d Ubuntu-24.04 --cd /mnt/c/loja-ia -- bash -lc "~/venvs/loja-ia/bin/python -m store_ai.evaluate"
wsl -d Ubuntu-24.04 --cd /mnt/c/loja-ia -- bash -lc "~/venvs/loja-ia/bin/python -m store_ai.evaluate en"
```

The first command measures Portuguese and the second, English. Each ends with a table of all the models already evaluated. Choose by the `dev` group and use the `test` group only to confirm. Read the answers too, in `evaluation/models` and `evaluation/en/models`, because the table does not measure how well they are written.

## Options

| Model | Lines in `.env` | Cost |
|---|---|---|
| Ollama (recommended) | `LLM_MODE=ollama`, `LLM_MODEL=gemma4:e2b`, `LLM_TIMEOUT=120`, `EMBEDDINGS_MODE=ollama`, `EMBEDDINGS_MODEL=qwen3-embedding:0.6b` | Free |
| Simulated | `LLM_MODE=simulated` | Free |
| OpenAI | `LLM_MODE=openai`, `LLM_MODEL=` the chosen model, `OPENAI_API_KEY=` your key | Paid per use, including the evaluation |

OpenAI was tested on 23 December 2026 with `gpt-6-luna`: almost 6 times faster, with results very close to Ollama's. See [evaluation/COMPARISON.md](evaluation/COMPARISON.md). Messages are masked before they are sent.

## Switching the embeddings

The embeddings are the model that finds the right document. The recommended one is `qwen3-embedding:0.6b`. To go back to the simple search, use `EMBEDDINGS_MODE=local` and leave `EMBEDDINGS_MODEL=` empty. To use another one, change both lines, calibrate again and only then restart:

```powershell
wsl -d Ubuntu-24.04 --cd /mnt/c/loja-ia -- bash -lc "~/venvs/loja-ia/bin/python -m store_ai.calibrate"
```

The command calibrates both languages; add `pt` or `en` to calibrate only one. Without calibration the API does not start, because each model uses a different score scale.

## If something goes wrong

| Symptom | What to check |
|---|---|
| "Service temporarily unavailable" | Is Ollama running? `wsl -d Ubuntu-24.04 -- ollama list` should show the models. Check the name in `LLM_MODEL` |
| The first answer is slow | Normal: the model leaves memory after 30 minutes without use |
| The API closes as soon as it opens | Read the last line of the window. It usually says what is missing in `.env` or in the calibration |
| Everything goes to the team | The model may not follow the requested format. Try another one |

## Not part of this switch

The sales forecasting and risk models are in `store_ai/sales_forecast.py` and `store_ai/churn_risk.py`. Changing them means changing the code, but not the API, n8n or Power BI.
