#!/usr/bin/env bash
# Mostra a chave desta cópia e abre a API.
set -euo pipefail
cd "$(dirname "$0")/.."
echo
echo "Chave para o botão Authorize (vale só para esta cópia):"
grep '^SERVICE_API_KEY=' .env | cut -d= -f2-
echo
if curl -fs http://127.0.0.1:8000/saude >/dev/null 2>&1; then
  echo "A API já está aberta. Veja a porta 8000 na aba PORTS (ou PORTAS)."
  exit 0
fi
echo "Quando aparecer 'Application startup complete', abra a porta 8000 na aba PORTS (ou PORTAS)."
exec .venv/bin/python -m uvicorn loja_ia.api:app
