#!/usr/bin/env bash
# Starts the API in the background, so that nothing in the terminal interrupts it, and shows the keys.
set -euo pipefail
cd "$(dirname "$0")/.."

is_up() { curl -fs http://127.0.0.1:8000/health >/dev/null 2>&1; }

.venv/bin/python -m store_ai.keys  # older copies get the keys they are missing

if ! is_up; then
  echo "Starting the API..."
  setsid nohup .venv/bin/python -m uvicorn store_ai.api:app >/tmp/loja-aurora.log 2>&1 </dev/null &
  for _ in $(seq 60); do
    if is_up; then break; fi
    sleep 1
  done
fi

if ! is_up; then
  echo "The API did not start. Last lines of the log:"
  tail -n 20 /tmp/loja-aurora.log
  exit 1
fi

echo
echo "API ready. Open port 8000 in the PORTS tab."
echo "Keys for the Authorize button (valid only for this copy):"
echo "  Service: $(grep '^SERVICE_API_KEY=' .env | cut -d= -f2-)"
echo "  Team:    $(grep '^TEAM_API_KEY=' .env | cut -d= -f2-)"
echo "  Reports: $(grep '^REPORTS_API_KEY=' .env | cut -d= -f2-)"
echo "To see the customers' login code: grep 'Access code' /tmp/loja-aurora.log | tail -n 1"
echo
echo "To see the keys or start the API again: bash .devcontainer/start.sh"
