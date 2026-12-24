#!/usr/bin/env bash
# Installs the dependencies and creates the data, the models and the .env.
set -euo pipefail
cd "$(dirname "$0")/.."
python -m venv .venv
.venv/bin/python -m pip install -q -r requirements.txt
.venv/bin/python -m store_ai.setup
