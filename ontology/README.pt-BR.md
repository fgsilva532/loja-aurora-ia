# Ontologia da Loja Aurora

[English](README.md) | **Português**

Mapa dos conceitos e das regras da loja, no padrão OWL. Com `ONTOLOGY=on` no `.env`, o assistente lê este arquivo ao abrir.

`loja-aurora.ttl` liga cada regra dos documentos de atendimento ao que ela afeta: a ação do cliente, o país, o status do pedido, o prazo e o trecho de origem. São 18 classes, 14 relações, 26 regras e as 24 seções de `documents/`. Os nomes estão em inglês, com rótulos em português e inglês. Clientes e pedidos de exemplo são inventados.

## Como abrir

1. Instale o [Protégé](https://github.com/protegeproject/protege-distribution/releases), que é gratuito.
2. Em **File > Open**, escolha `loja-aurora.ttl`.
3. Em **Entities > Classes**, veja os conceitos. Em **Window > Tabs > OntoGraf**, clique em um deles para desenhar as ligações.
4. No menu **Reasoner**, escolha **HermiT** e clique em **Start reasoner** para ver as conclusões automáticas.

Exemplo: o pedido A é de um cliente do Brasil e foi pago com cartão. O raciocinador conclui sozinho que ele aceita parcelamento.

## O que foi conferido

- O HermiT não encontrou contradições e classificou os quatro pedidos de exemplo como esperado. Isso foi conferido antes de os nomes passarem para o inglês; os testes automáticos cobrem a versão atual.
- Os prazos, valores e percentuais registrados como dados no arquivo existem nos documentos de origem.
- Um teste automático falha se os documentos mudarem e a ontologia não acompanhar.

## Como o assistente a usa

`store_ai/ontology.py` consulta o país e o status exigidos por cada regra. As outras formas de dizer das ações ficam no arquivo como documentação, mas não entram na busca, porque não ajudaram nas perguntas de teste. A comparação está em [evaluation/COMPARISON.md](../evaluation/COMPARISON.md#ontology).

As conclusões do raciocinador servem para explorar o mapa no Protégé. O assistente lê as regras diretamente, sem raciocinador.
