# Como trocar de modelo

O modelo é escolhido no arquivo `.env`. O código não muda. Os comandos abaixo são para o PowerShell e usam a instalação no WSL em `C:\loja-ia`.

## Troca básica

Exemplo: passar do Gemma para o Qwen, que já está instalado.

1. Abra a configuração: `notepad C:\loja-ia\.env`
2. Troque `LLM_MODEL=gemma4:e2b` por `LLM_MODEL=qwen3.5:4b` e salve.
3. Feche as janelas da API e do n8n e dê dois cliques em `iniciar.cmd`.
4. Faça uma pergunta em http://localhost:8000/docs. O campo `modelo` da resposta deve mostrar `ollama:qwen3.5:4b`.

Para voltar, refaça os passos com o nome anterior.

## Instalar outro modelo do Ollama

Escolha um modelo em https://ollama.com/library. Em um notebook sem placa de vídeo, prefira os de até uns 5 GB.

```powershell
wsl -d Ubuntu-24.04 -- ollama pull NOME-DO-MODELO
wsl -d Ubuntu-24.04 -- ollama list
```

Depois, use o nome em `LLM_MODEL`. Para apagar um modelo e liberar espaço: `wsl -d Ubuntu-24.04 -- ollama rm NOME-DO-MODELO`.

## Avaliar antes de adotar

Depois de mudar o `.env`, rode as mesmas perguntas com o modelo novo:

```powershell
wsl -d Ubuntu-24.04 --cd /mnt/c/loja-ia -- bash -lc "~/venvs/loja-ia/bin/python -m store_ai.evaluate"
```

No final aparece uma tabela com todos os modelos já avaliados. Escolha pelo grupo `dev` e use o grupo `teste` só para conferir. Leia também o texto das respostas em `avaliacao/modelos`, porque a tabela não mede se a redação ficou boa.

## Opções

| Modelo | Linhas do `.env` | Custo |
|---|---|---|
| Ollama (atual) | `LLM_MODO=ollama`, `LLM_MODEL=gemma4:e2b`, `LLM_TEMPO_LIMITE=120`, `EMBEDDINGS_MODO=ollama`, `EMBEDDINGS_MODEL=qwen3-embedding:0.6b` | Grátis |
| Simulado | `LLM_MODO=simulado` | Grátis |
| OpenAI | `LLM_MODO=openai`, `LLM_MODEL=` o modelo escolhido, `OPENAI_API_KEY=` a sua chave | Pago por uso, inclusive na avaliação |

A OpenAI foi testada em 23/12/2026 com o `gpt-6-luna`: quase 6 vezes mais rápida e com acertos muito próximos aos do Ollama. Veja [avaliacao/COMPARACAO.md](avaliacao/COMPARACAO.md). As mensagens vão para ela já mascaradas.

## Trocar os embeddings

Os embeddings são o modelo que encontra o documento certo. O ativo é o `qwen3-embedding:0.6b`. Para voltar à busca simples, use `EMBEDDINGS_MODO=local` e deixe `EMBEDDINGS_MODEL=` vazio. Para usar outro, mude as duas linhas, recalibre e só depois reinicie:

```powershell
wsl -d Ubuntu-24.04 --cd /mnt/c/loja-ia -- bash -lc "~/venvs/loja-ia/bin/python -m store_ai.calibrate"
```

Sem a calibração, a API não abre, porque cada modelo usa uma escala de notas diferente.

## Se algo der errado

| Sintoma | O que verificar |
|---|---|
| "Serviço temporariamente indisponível" | O Ollama está ativo? `wsl -d Ubuntu-24.04 -- ollama list` deve mostrar os modelos. Confira o nome em `LLM_MODEL` |
| A primeira resposta demora | Normal: o modelo sai da memória depois de 30 minutos sem uso |
| A API fecha ao abrir | Leia a última linha da janela. Costuma indicar o que falta no `.env` ou a calibração |
| Tudo vai para a equipe | O modelo pode não respeitar o formato pedido. Teste outro |

## Fora desta troca

Os modelos de previsão de vendas e de risco ficam em `store_ai/sales_forecast.py` e `store_ai/churn_risk.py`. Mudá-los exige alterar o código, mas não a API, o n8n nem o Power BI.
