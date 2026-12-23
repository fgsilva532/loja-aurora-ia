"""Roda dentro do Odoo (odoo shell), chamado por instalar.sh. Pode ser repetido sem duplicar nada.

Cria os clientes, os produtos e os pedidos fictícios, a senha do administrador e o usuário do
assistente, com uma chave que só lê.
"""

import csv
import os
import secrets
from datetime import datetime, timedelta
from pathlib import Path

DADOS = Path("/tmp/loja")
LOTE = 1000
env = env(context=dict(env.context, tracking_disable=True, mail_create_nosubscribe=True,  # noqa: F821
                       mail_create_nolog=True, no_reset_password=True, lang="pt_BR"))


def ler(nome):
    with open(DADOS / nome, encoding="utf-8", newline="") as arquivo:
        return list(csv.DictReader(arquivo))


def em_lotes(itens):
    for i in range(0, len(itens), LOTE):
        yield itens[i:i + LOTE]


# Português e reais. A moeda só pode mudar antes do primeiro lançamento contábil.
env["res.lang"]._activate_lang("pt_BR")
reais = env.ref("base.BRL")
reais.active = True
empresa = env.company
if empresa.currency_id != reais:
    empresa.write({"name": "Loja Aurora", "currency_id": reais.id})

admin = env.ref("base.user_admin")
admin.write({"password": os.environ["ODOO_ADMIN_SENHA"], "lang": "pt_BR", "tz": "America/Sao_Paulo"})

paises = {"BR": env.ref("base.br").id, "PT": env.ref("base.pt").id}
Cliente, Pedido, Produto = env["res.partner"], env["sale.order"], env["product.product"]
clientes = {c.ref: c.id for c in Cliente.search([("ref", "!=", False)])}
novos = [c for c in ler("clientes.csv") if c["cliente_id"] not in clientes]
for lote in em_lotes(novos):
    criados = Cliente.create([{"name": c["nome"], "email": c["email"], "ref": c["cliente_id"],
                               "country_id": paises[c["pais"]]} for c in lote])
    clientes.update({c.ref: c.id for c in criados})
    env.cr.commit()

linhas = ler("pedidos.csv")
produtos = {}
for categoria in sorted({x["categoria"] for x in linhas}):
    produtos[categoria] = (Produto.search([("name", "=", categoria)], limit=1)
                           or Produto.create({"name": categoria, "type": "consu", "taxes_id": False})).id

ja_existem = set(Pedido.search([]).mapped("name"))
faltam = [x for x in linhas if x["pedido_id"] not in ja_existem]
for n, lote in enumerate(em_lotes(faltam), 1):
    Pedido.create([{
        "name": x["pedido_id"], "partner_id": clientes[x["cliente_id"]], "state": "sale",
        # Meio-dia, para a data ser a mesma no Brasil, em Portugal e no horário do servidor.
        "date_order": f"{x['data']} 12:00:00", "commitment_date": f"{x['entrega_prevista']} 12:00:00",
        "loja_status": x["status"],
        "order_line": [(0, 0, {"product_id": produtos[x["categoria"]], "name": x["categoria"], "product_uom_qty": 1,
                               "qty_delivered": int(x["status"] == "entregue"),
                               "price_unit": float(x["valor"]), "tax_ids": False})],
    } for x in lote])
    env.cr.commit()
    env.invalidate_all()
    print(f"pedidos: {min(n * LOTE, len(faltam))} de {len(faltam)}", flush=True)

robo = env["res.users"].with_context(active_test=False).search([("login", "=", "assistente")])
if not robo:
    robo = env["res.users"].create({"name": "Assistente de IA", "login": "assistente", "password": secrets.token_urlsafe(32),
                                    "group_ids": [(6, 0, [env.ref("loja_aurora.grupo_assistente").id])]})
if os.environ.get("CRIAR_CHAVE") == "sim":
    chaves = env["res.users.apikeys"].search([("user_id", "=", robo.id)])
    chaves._remove()  # só a chave nova vale
    chave = env["res.users.apikeys"].with_user(robo)._generate(
        "rpc", "Assistente Loja Aurora", datetime.now() + timedelta(days=364), readonly=True)
    (DADOS / "chave").write_text(chave)
env.cr.commit()
print(f"No Odoo: {len(clientes)} clientes e {Pedido.search_count([])} pedidos.")
