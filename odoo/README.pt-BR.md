# Pedidos no Odoo

[English](README.md) | **Português**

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
