# Loja Aurora ontology

**English** | [Português](README.pt-BR.md)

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
