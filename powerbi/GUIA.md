# Relatório no Power BI Desktop

## Jeito rápido

1. Rode `python -m store_ai.setup`, que cria os arquivos em `powerbi/dados`.
2. Abra `powerbi/LojaAurora.pbip` com dois cliques e clique em **Atualizar** na Página Inicial.
3. Se o projeto não estiver em `C:\loja-ia`, troque o caminho em **Transformar dados > Editar parâmetros**.

O relatório já traz as tabelas, as relações, as medidas e três páginas: Sales, Forecast e Customers. Para gerar um arquivo único, use **Salvar como** e escolha `.pbix`.

O restante deste guia mostra como montar tudo à mão, o que é útil para aprender e explicar o relatório.

## Montar à mão

1. Rode `python -m store_ai.setup`, que cria os arquivos em `powerbi/dados`.
2. No Power BI Desktop, abra **Transformar dados** e crie o parâmetro de texto `DataFolder` com o caminho completo dessa pasta.
3. Para cada bloco de `queries.m`, crie uma **Consulta Nula**, cole o bloco no **Editor Avançado** e dê à consulta o nome indicado. Depois clique em **Fechar e Aplicar**.
4. Em **Exibição de modelo**, confira estas relações, todas de um para muitos e com filtro em uma direção:

| Lado "um" | Lado "muitos" |
|---|---|
| d_calendar[date] | f_orders[date] |
| d_calendar[date] | f_total_forecasts[target_date] |
| d_calendar[date] | f_category_forecasts[target_date] |
| d_categories[category] | f_orders[category] |
| d_categories[category] | f_category_forecasts[category] |
| d_customers[customer_id] | f_orders[customer_id] |

A relação entre d_customers e f_churn_risk é de um para um, pelo `customer_id`. Marque `d_calendar` como tabela de datas.

5. Crie as medidas de `measures.dax`. Formate as taxas e os erros como porcentagem.

### Páginas sugeridas

- **Sales:** cartões com Revenue, Orders e Average Order Value; linha de Revenue por `year_month`; barras por categoria; filtro por país.
- **Forecast:** linha com Revenue, Daily Forecast, Daily Lower Bound e Daily Upper Bound por data, de agosto a dezembro de 2026; cartões com Model Error e Simple Method Error.
- **Customers:** cartões com High-Risk Customers e High-Risk Rate; tabela com `customer_id`, probabilidade e país, da maior para a menor probabilidade.

O total tem um modelo próprio, por isso não é igual à soma das previsões por categoria.
