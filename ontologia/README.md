# Ontologia da Loja Aurora

Mapa dos conceitos e das regras da loja, no padrão OWL. **É um estudo: o assistente ainda não usa este arquivo.**

`loja-aurora.ttl` liga cada regra dos documentos de atendimento ao que ela afeta: a ação do cliente, o país, o status do pedido, o prazo e o trecho de origem. São 18 classes, 14 relações, 26 regras e as 24 seções de `documentos/`. Clientes e pedidos de exemplo são inventados.

## Como abrir

1. Instale o [Protégé](https://github.com/protegeproject/protege-distribution/releases), que é gratuito.
2. Em **File > Open**, escolha `loja-aurora.ttl`.
3. Em **Entities > Classes**, veja os conceitos. Em **Window > Tabs > OntoGraf**, clique em um deles para desenhar as ligações.
4. No menu **Reasoner**, escolha **HermiT** e clique em **Start reasoner** para ver as conclusões automáticas.

Exemplo: o pedido A é de um cliente do Brasil e foi pago com cartão. O raciocinador conclui sozinho que ele aceita parcelamento.

## O que foi conferido

- O HermiT não encontrou contradições e classificou os quatro pedidos de exemplo como esperado.
- Os prazos, valores e percentuais registrados como dados no arquivo existem nos documentos de origem.

## Próximo passo

Comparar o assistente **com e sem** a ontologia, com as mesmas perguntas. Ela ajudaria a busca a reconhecer outras formas de dizer e conferiria se a regra vale para o país do cliente e o status do pedido. Só será ligada se aumentar os acertos sem responder ao que deveria ir para a equipe.
