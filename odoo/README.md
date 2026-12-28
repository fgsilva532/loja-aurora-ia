# Orders in Odoo

**English** | [Português](README.pt-BR.md)

Odoo is an ERP: the system where a company records customers, sales and deliveries. Here it plays the part of the store's system. The assistant asks it for the status of an order and never writes anything.

```
Customer > chat > API > assistant > Odoo (read-only) > order status
Store team > Odoo screens > changes the status
```

This is the Community edition, free and open source. It runs on your own computer, in Docker, with fictional customers and orders.

## Installing

You need Docker, and to have run `python -m store_ai.setup`. On Ubuntu (WSL), inside the project folder:

```bash
bash odoo/install.sh
```

The command downloads Odoo, installs the store's module, copies the orders and creates the assistant's key in `.env`. It takes about 5 minutes and can be repeated without duplicating orders. If the project's Python is not in `.venv`, use `PYTHON=/path/to/python bash odoo/install.sh`.

Then change this line in `.env` and restart the API:

```
ORDERS_SOURCE=odoo
```

To go back to the demo database, use `ORDERS_SOURCE=database`.

## Trying it

1. Open http://localhost:8069 and log in as `admin`. The password is in `odoo/.env`, under `ODOO_ADMIN_PASSWORD`.
2. In **Sales > Orders**, find order `126978` and open it.
3. In the chat, log in as `cliente4@example.com` and ask `Where is order 126978?`.
4. In Odoo, change **Delivery status** and save. Go back to the chat, without asking again: the notice with the new status appears within 20 seconds.

The notice covers the last 5 orders the customer asked about, while they are logged in to the chat (a login lasts 30 minutes). A customer who logs in again sees the changes of the last 7 days. The status the customer already knows is stored in the API's database; nothing is written to Odoo.

## What is in the folder

| File | What it is for |
|---|---|
| `compose.yaml` | Describes the two programs that Docker runs: Odoo and its PostgreSQL database |
| `install.sh` | Does the whole installation |
| `prepare.py` | Runs inside Odoo and creates the customers, the orders and the key |
| `addons/loja_aurora/` | Odoo module: the status field, the screens and the query that the assistant can read |

The status field is called `store_delivery_status`, because Odoo already uses `delivery_status` for something else.

On the assistant's side, the query is in `store_ai/odoo.py` and uses Odoo's [JSON-2 API](https://www.odoo.com/documentation/19.0/developer/reference/external_api.html).

## Security

- **Read-only, in three layers:** the key is of a read-only type, the assistant's user can only read one query, and that query does not accept writing.
- **Only what is needed:** the query has the number, date, category, amount, status, expected delivery and customer number. Name, email and address are left out.
- **Only the owner sees the order:** the customer number comes from the login and goes into the filter. The assistant checks it again when the response arrives.
- **Only on this computer:** Odoo listens on `127.0.0.1`, and the screen that creates and deletes databases is turned off.
- **If Odoo stops:** the question about the order goes to the team, with a notice. The assistant does not show an old status, and the chat only reports changes again when Odoo responds. General questions keep working.

The key is valid for one year. `bash odoo/install.sh --new-key` creates another one and cancels the previous one; restart the API afterwards.

## Limits

- The login, the customer's country, the forecasts and Power BI still use the demo database. Only the order comes from Odoo.
- An order created later in Odoo only appears in the chat if the customer has the store's number in **Reference** and the order has a 6-digit name.
- The automated tests imitate Odoo. The module was checked in a real Odoo 20: 250 randomly chosen orders gave the same result in both systems.

## Stopping and deleting

```bash
docker compose --env-file odoo/.env -f odoo/compose.yaml stop      # stops it and keeps the data
docker compose --env-file odoo/.env -f odoo/compose.yaml up -d     # starts it again
docker compose --env-file odoo/.env -f odoo/compose.yaml down -v   # deletes everything in Odoo
```
