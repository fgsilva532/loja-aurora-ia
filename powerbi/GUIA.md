# Relatório no Power BI Desktop

## Jeito rápido

1. Rode `python -m loja_ia.preparar`, que cria os arquivos em `powerbi/dados`.
2. Abra `powerbi/LojaAurora.pbip` com dois cliques e clique em **Atualizar** na Página Inicial.
3. Se o projeto não estiver em `C:\loja-ia`, troque o caminho em **Transformar dados > Editar parâmetros**.

O relatório já traz as tabelas, as relações, as medidas e três páginas: Vendas, Previsão e Clientes. Para gerar um arquivo único, use **Salvar como** e escolha `.pbix`.

O restante deste guia mostra como montar tudo à mão, o que é útil para aprender e explicar o relatório.

## Montar à mão

1. Rode `python -m loja_ia.preparar`, que cria os arquivos em `powerbi/dados`.
2. No Power BI Desktop, abra **Transformar dados** e crie o parâmetro de texto `PastaDados` com o caminho completo dessa pasta.
3. Para cada bloco de `consultas.m`, crie uma **Consulta Nula**, cole o bloco no **Editor Avançado** e dê à consulta o nome indicado. Depois clique em **Fechar e Aplicar**.
4. Em **Exibição de modelo**, confira estas relações, todas de um para muitos e com filtro em uma direção:

| Lado "um" | Lado "muitos" |
|---|---|
| d_calendario[data] | f_pedidos[data] |
| d_calendario[data] | f_previsao_total[data_prevista] |
| d_calendario[data] | f_previsao_categoria[data_prevista] |
| d_categoria[categoria] | f_pedidos[categoria] |
| d_categoria[categoria] | f_previsao_categoria[categoria] |
| d_cliente[cliente_id] | f_pedidos[cliente_id] |

A relação entre d_cliente e f_risco_cliente é de um para um, pelo `cliente_id`. Marque `d_calendario` como tabela de datas.

5. Crie as medidas de `medidas.dax`. Formate as taxas e os erros como porcentagem.

### Páginas sugeridas

- **Vendas:** cartões com Receita, Pedidos e Ticket médio; linha de Receita por `ano_mes`; barras por categoria; filtro por país.
- **Previsão:** linha com Receita, Previsto diário, Limite inferior diário e Limite superior diário por data, de agosto a dezembro de 2026; cartões com Erro do modelo e Erro do método simples.
- **Clientes:** cartões com Clientes em alto risco e Taxa de alto risco; tabela com `cliente_id`, probabilidade e país, da maior para a menor probabilidade.

O total tem um modelo próprio, por isso não é igual à soma das previsões por categoria.
