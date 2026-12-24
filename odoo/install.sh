#!/usr/bin/env bash
# Installs Odoo Community in Docker, with the fictitious orders, and creates the assistant's read-only key.
# Run it on Ubuntu (WSL), in the project folder: bash odoo/install.sh
# It can be repeated: whatever exists stays as it is. With --new-key, it replaces the assistant's key.
# PYTHON=path chooses the project's Python, if it is not in .venv.
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=${PYTHON:-.venv/bin/python}
umask 077  # the files created here hold passwords

[ -f dados/store.db ] || { echo "The data is missing. Run first: $PYTHON -m store_ai.setup"; exit 1; }
if [ ! -f odoo/.env ]; then
  { echo "ODOO_DB_PASSWORD=$(openssl rand -hex 24)"; echo "ODOO_ADMIN_PASSWORD=$(openssl rand -hex 8)"; } > odoo/.env
fi
# Installations made before the names were changed to English keep their passwords.
sed -i 's/^ODOO_BANCO_SENHA=/ODOO_DB_PASSWORD=/; s/^ODOO_ADMIN_SENHA=/ODOO_ADMIN_PASSWORD=/' odoo/.env
compose() { docker compose --env-file odoo/.env -f odoo/compose.yaml "$@"; }

folder=$(mktemp -d)
trap 'rm -rf "$folder"' EXIT
"$PYTHON" -m store_ai.odoo export "$folder"
create=no
if [ "${1:-}" = "--new-key" ] || ! grep -qE '^ODOO_API_KEY=.+' .env; then create=yes; fi

echo "Downloading Odoo and installing the module. The first time takes a few minutes."
# The old database container must stop before the new one opens the same files. The data stays in the volumes.
if [ -n "$(docker ps -aq -f label=com.docker.compose.project=loja-aurora-odoo -f label=com.docker.compose.service=banco)" ]; then
  compose down --remove-orphans
fi
compose up -d --wait database
compose stop odoo 2>/dev/null
compose run --rm -T odoo odoo -d loja_aurora -i loja_aurora -u loja_aurora \
  --without-demo --stop-after-init --no-http --log-level=warn

echo "Checking the orders."
# A separate container: the data and the key go through a temporary folder, deleted at the end.
job=$(compose run -d -T --entrypoint sleep odoo 3600)
trap 'docker rm -f "$job" >/dev/null 2>&1; rm -rf "$folder"' EXIT
docker cp -q "$folder/." "$job:/tmp/store"
docker exec -u root "$job" chown -R odoo /tmp/store
docker exec -i -e CREATE_KEY="$create" --env-file odoo/.env "$job" \
  /entrypoint.sh odoo shell -d loja_aurora --no-http --log-level=warn < odoo/prepare.py
if [ "$create" = yes ]; then
  docker exec "$job" cat /tmp/store/key | "$PYTHON" -m store_ai.odoo store-key
fi
docker rm -f "$job" >/dev/null

compose up -d odoo
echo "Odoo is running: http://localhost:8069 (user admin; the password is in odoo/.env)."
echo "To make the assistant use the orders from Odoo, set ORDERS_SOURCE=odoo in .env and restart the API."
