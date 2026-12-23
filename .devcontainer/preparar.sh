#!/usr/bin/env bash
# Instala as dependências e cria os dados, os modelos e o .env.
set -euo pipefail
cd "$(dirname "$0")/.."
python -m venv .venv
.venv/bin/python -m pip install -q -r requirements.txt
.venv/bin/python -m loja_ia.preparar
