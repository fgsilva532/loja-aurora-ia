"""Runs inside Odoo (odoo shell), called by install.sh. It can be repeated without duplicating anything.

Creates the fictitious customers, products and orders, the administrator's password and the assistant's
user, with a key that only reads.
"""

import csv
import os
import secrets
from datetime import datetime, timedelta
from pathlib import Path

DATA = Path("/tmp/store")
BATCH = 1000
env = env(context=dict(env.context, tracking_disable=True, mail_create_nosubscribe=True,  # noqa: F821
                       mail_create_nolog=True, no_reset_password=True, lang="en_US"))


def read(name):
    with open(DATA / name, encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def batches(items):
    for i in range(0, len(items), BATCH):
        yield items[i:i + BATCH]


# Brazilian reais. The currency can only change before the first accounting entry.
real = env.ref("base.BRL")
real.active = True
company = env.company
if company.currency_id != real:
    company.write({"name": "Aurora AI Store", "currency_id": real.id})
elif company.name == "Loja Aurora":  # the name used by earlier installations
    company.name = "Aurora AI Store"

admin = env.ref("base.user_admin")
admin.write({"password": os.environ["ODOO_ADMIN_PASSWORD"], "lang": "en_US", "tz": "America/Sao_Paulo"})

countries = {"BR": env.ref("base.br").id, "PT": env.ref("base.pt").id}
Customer, Order, Product = env["res.partner"], env["sale.order"], env["product.product"]
customers = {c.ref: c.id for c in Customer.search([("ref", "!=", False)])}
for batch in batches([c for c in read("customers.csv") if c["customer_id"] not in customers]):
    created = Customer.create([{"name": c["name"], "email": c["email"], "ref": c["customer_id"],
                                "country_id": countries[c["country"]]} for c in batch])
    customers.update({c.ref: c.id for c in created})
    env.cr.commit()

rows = read("orders.csv")
products = {}
for category in sorted({x["category"] for x in rows}):
    products[category] = (Product.search([("name", "=", category)], limit=1)
                          or Product.create({"name": category, "type": "consu", "taxes_id": False})).id

existing = set(Order.search([]).mapped("name"))
missing = [x for x in rows if x["order_id"] not in existing]
for n, batch in enumerate(batches(missing), 1):
    Order.create([{
        "name": x["order_id"], "partner_id": customers[x["customer_id"]], "state": "sale",
        # Noon, so the date is the same in Brazil, in Portugal and in the server's time zone.
        "date_order": f"{x['date']} 12:00:00", "commitment_date": f"{x['expected_delivery']} 12:00:00",
        "store_delivery_status": x["status"],
        "order_line": [(0, 0, {"product_id": products[x["category"]], "name": x["category"], "product_uom_qty": 1,
                               "qty_delivered": int(x["status"] == "delivered"),
                               "price_unit": float(x["amount"]), "tax_ids": False})],
    } for x in batch])
    env.cr.commit()
    env.invalidate_all()
    print(f"orders: {min(n * BATCH, len(missing))} of {len(missing)}", flush=True)

robot = env["res.users"].with_context(active_test=False).search([("login", "=", "assistant")])
if not robot:
    robot = env["res.users"].create({"name": "AI assistant", "login": "assistant", "password": secrets.token_urlsafe(32),
                                     "group_ids": [(6, 0, [env.ref("loja_aurora.assistant_group").id])]})
if os.environ.get("CREATE_KEY") == "yes":
    env["res.users.apikeys"].search([("user_id", "=", robot.id)])._remove()  # only the new key is valid
    key = env["res.users.apikeys"].with_user(robot)._generate(
        "rpc", "Aurora AI Store assistant", datetime.now() + timedelta(days=364), readonly=True)
    (DATA / "key").write_text(key)
env.cr.commit()
print(f"In Odoo: {len(customers)} customers and {Order.search_count([])} orders.")
