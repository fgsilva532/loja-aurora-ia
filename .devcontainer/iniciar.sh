#!/usr/bin/env bash
# Abre a API em segundo plano, para que nada no terminal a interrompa, e mostra a chave.
set -euo pipefail
cd "$(dirname "$0")/.."

no_ar() { curl -fs http://127.0.0.1:8000/saude >/dev/null 2>&1; }

if ! no_ar; then
  echo "Abrindo a API..."
  setsid nohup .venv/bin/python -m uvicorn loja_ia.api:app >/tmp/loja-aurora.log 2>&1 </dev/null &
  for _ in $(seq 60); do
    if no_ar; then break; fi
    sleep 1
  done
fi

if ! no_ar; then
  echo "A API não abriu. Últimas linhas do registro:"
  tail -n 20 /tmp/loja-aurora.log
  exit 1
fi

echo
echo "API pronta. Abra a porta 8000 na aba PORTS (ou PORTAS)."
echo "Chave para o botão Authorize (vale só para esta cópia):"
grep '^SERVICE_API_KEY=' .env | cut -d= -f2-
echo
echo "Se precisar ver a chave ou abrir a API de novo: bash .devcontainer/iniciar.sh"
