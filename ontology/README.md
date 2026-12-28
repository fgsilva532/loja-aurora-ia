# Aurora AI Store ontology

**English** | [Português](#ontologia-da-loja-aurora)

A map of the store's concepts and rules, in the OWL standard. With `ONTOLOGY=on` in `.env`, the assistant reads this file when it starts.

`loja-aurora.ttl` links each rule in the support documents to what it affects: the customer's action, the country, the order status, the deadline and the source passage. It has 18 classes, 14 relations, 26 rules and the 24 sections of `documents/`. The names are in English, with labels in Portuguese and English. The example customers and orders are made up.

## How to open it

1. Install [Protégé](https://github.com/protegeproject/protege-distribution/releases), which is free.
2. In **File > Open**, choose `loja-aurora.ttl`.
3. In **Entities > Classes**, see the concepts. In **Window > Tabs > OntoGraf**, click one of them to draw its links.
4. In the **Reasoner** menu, choose **HermiT** and click **Start reasoner** to see the automatic conclusions.

Example: order A belongs to a customer in Brazil and was paid by card. The reasoner concludes by itself that it can be paid in installments.

## What was checked

- HermiT found no contradictions and classified the four example orders as expected. This was checked before the names were translated into English; the automated tests cover the current version.
- The deadlines, amounts and percentages recorded as data in the file exist in the source documents.
- An automated test fails if the documents change and the ontology does not follow.

## How the assistant uses it

`store_ai/ontology.py` looks up the country and the status that each rule requires. The other ways of naming each action stay in the file as documentation but are not used in the search, because they did not help on the test questions. The comparison is in [evaluation/COMPARISON.md](../evaluation/COMPARISON.md#ontology).

The reasoner's conclusions are for exploring the map in Protégé. The assistant reads the rules directly, without a reasoner.

---

# Ontologia da Loja Aurora

[English](#aurora-ai-store-ontology) | **Português**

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
