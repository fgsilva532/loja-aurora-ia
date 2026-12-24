#!/usr/bin/env bash
# Instala o Odoo Community em Docker, com os pedidos fictícios, e cria a chave de leitura do assistente.
# Rode no Ubuntu (WSL), na pasta do projeto: bash odoo/instalar.sh
# Pode ser repetido: o que já existe fica como está. Com --nova-chave, troca a chave do assistente.
# PYTHON=caminho escolhe o Python do projeto, se ele não estiver em .venv.
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHON=${PYTHON:-.venv/bin/python}
umask 077  # os arquivos criados aqui têm senhas

[ -f dados/loja.db ] || { echo "Faltam os dados. Rode antes: $PYTHON -m store_ai.setup"; exit 1; }
if [ ! -f odoo/.env ]; then
  { echo "ODOO_BANCO_SENHA=$(openssl rand -hex 24)"; echo "ODOO_ADMIN_SENHA=$(openssl rand -hex 8)"; } > odoo/.env
fi
compor() { docker compose --env-file odoo/.env -f odoo/compose.yaml "$@"; }

pasta=$(mktemp -d)
trap 'rm -rf "$pasta"' EXIT
"$PYTHON" -m store_ai.odoo exportar "$pasta"
criar=nao
if [ "${1:-}" = "--nova-chave" ] || ! grep -qE '^ODOO_API_KEY=.+' .env; then criar=sim; fi

echo "Baixando o Odoo e instalando o módulo. A primeira vez leva alguns minutos."
compor up -d --wait banco
compor stop odoo 2>/dev/null
compor run --rm -T odoo odoo -d loja_aurora -i loja_aurora -u loja_aurora --load-language=pt_BR \
  --without-demo --stop-after-init --no-http --log-level=warn

echo "Conferindo os pedidos."
# Contêiner à parte: os dados e a chave passam por uma pasta temporária, apagada no fim.
trabalho=$(compor run -d -T --entrypoint sleep odoo 3600)
trap 'docker rm -f "$trabalho" >/dev/null 2>&1; rm -rf "$pasta"' EXIT
docker cp -q "$pasta/." "$trabalho:/tmp/loja"
docker exec -u root "$trabalho" chown -R odoo /tmp/loja
docker exec -i -e CRIAR_CHAVE="$criar" --env-file odoo/.env "$trabalho" \
  /entrypoint.sh odoo shell -d loja_aurora --no-http --log-level=warn < odoo/preparar.py
if [ "$criar" = sim ]; then
  docker exec "$trabalho" cat /tmp/loja/chave | "$PYTHON" -m store_ai.odoo guardar-chave
fi
docker rm -f "$trabalho" >/dev/null

compor up -d odoo
echo "Odoo no ar: http://localhost:8069 (usuário admin; a senha está em odoo/.env)."
echo "Para o assistente usar os pedidos do Odoo, ponha PEDIDOS_ORIGEM=odoo no .env e reinicie a API."
