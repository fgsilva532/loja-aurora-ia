# Orders in Odoo

**English** | [Português](#pedidos-no-odoo)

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

---

# Pedidos no Odoo

[English](#orders-in-odoo) | **Português**

O Odoo é um ERP: o sistema em que uma empresa registra clientes, vendas e entregas. Aqui ele faz o papel do sistema da loja. O assistente pergunta a ele o status de um pedido e nunca grava nada.

```
Cliente > chat > API > assistente > Odoo (só leitura) > status do pedido
Equipe da loja > telas do Odoo > muda o status
```

É a versão Community, gratuita e de código aberto. Roda no próprio computador, em Docker, com clientes e pedidos fictícios.

## Instalar

É preciso ter o Docker e já ter rodado `python -m store_ai.setup`. No Ubuntu (WSL), dentro da pasta do projeto:

```bash
bash odoo/install.sh
```

O comando baixa o Odoo, instala o módulo da loja, copia os pedidos e cria a chave do assistente no `.env`. Leva cerca de 5 minutos e pode ser repetido, sem duplicar pedidos. Se o Python do projeto não estiver em `.venv`, use `PYTHON=/caminho/python bash odoo/install.sh`.

Depois, no `.env`, mude esta linha e reinicie a API:

```
ORDERS_SOURCE=odoo
```

Para voltar ao banco da demonstração, use `ORDERS_SOURCE=database`.

## Experimentar

1. Abra http://localhost:8069 e entre com o usuário `admin`. A senha está em `odoo/.env`, em `ODOO_ADMIN_PASSWORD`.
2. Em **Sales > Orders**, procure o pedido `126978` e abra-o.
3. No chat, entre como `cliente4@example.com` e pergunte `Onde está o pedido 126978?`.
4. No Odoo, mude **Delivery status** e salve. Volte ao chat, sem perguntar de novo: o aviso com o status novo aparece em até 20 segundos.

O aviso vale para os 5 últimos pedidos pelos quais o cliente perguntou, enquanto ele estiver dentro do chat (a entrada dura 30 minutos). Quem entra de novo vê as mudanças dos últimos 7 dias. O status que o cliente já conhece fica guardado no banco da API; no Odoo, nada é gravado.

## O que há na pasta

| Arquivo | Para que serve |
|---|---|
| `compose.yaml` | Descreve os dois programas que o Docker abre: o Odoo e o banco PostgreSQL dele |
| `install.sh` | Faz a instalação inteira |
| `prepare.py` | Roda dentro do Odoo e cria clientes, pedidos e a chave |
| `addons/loja_aurora/` | Módulo do Odoo: o campo de status, as telas e a consulta que o assistente pode ler |

O campo do status se chama `store_delivery_status`, porque o Odoo já usa `delivery_status` para outra coisa.

Do lado do assistente, a consulta fica em `store_ai/odoo.py` e usa a [API JSON-2](https://www.odoo.com/documentation/19.0/developer/reference/external_api.html) do Odoo.

## Segurança

- **Só leitura, em três camadas:** a chave é do tipo que só lê, o usuário do assistente só pode ler uma consulta, e essa consulta não aceita gravação.
- **Só o necessário:** a consulta traz número, data, categoria, valor, status, entrega prevista e o número do cliente. Nome, e-mail e endereço ficam de fora.
- **Só o dono vê o pedido:** o número do cliente vem do login e vai no filtro. O assistente confere de novo quando a resposta chega.
- **Só neste computador:** o Odoo atende em `127.0.0.1`, e a tela que cria e apaga bancos está desligada.
- **Se o Odoo parar:** a pergunta sobre o pedido vai para a equipe, com um aviso. O assistente não mostra um status antigo, e o chat só volta a avisar mudanças quando o Odoo responder. As perguntas gerais continuam funcionando.

A chave vale por um ano. `bash odoo/install.sh --new-key` cria outra e cancela a anterior; reinicie a API depois.

## Limites

- O login, o país do cliente, as previsões e o Power BI continuam no banco da demonstração. Só o pedido vem do Odoo.
- Um pedido criado depois no Odoo só aparece no chat se o cliente tiver o número da loja em **Reference** e o pedido tiver 6 dígitos no nome.
- Os testes automáticos imitam o Odoo. O módulo foi conferido em um Odoo 20 de verdade: 250 pedidos sorteados deram o mesmo resultado nos dois sistemas.

## Desligar e apagar

```bash
docker compose --env-file odoo/.env -f odoo/compose.yaml stop      # desliga e guarda os dados
docker compose --env-file odoo/.env -f odoo/compose.yaml up -d     # liga de novo
docker compose --env-file odoo/.env -f odoo/compose.yaml down -v   # apaga tudo o que está no Odoo
```
