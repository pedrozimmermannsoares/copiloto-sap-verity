---
id: KB-IV-008
layer: 2
process: MM-IV
transactions: ["ME23N"]
symptoms: ["histórico do pedido", "pedido sem histórico"]
discriminators: ["purchase_order", "item"]
release: "S/4HANA [VERIFICAR]"
sources: ["SAP Help — histórico de pedido de compra [VERIFICAR URL]"]
owner: "equipe MM-IV"
valid_until: "2027-09-14"
status: published
---

# Histórico do pedido

O histórico do pedido ajuda a confrontar entradas de mercadoria e faturas
relacionadas. No protótipo, o retorno da tool de pedido é a evidência da leitura
do fixture; o texto do chamado sozinho não substitui esse retorno.

## Verificações

Use o número do pedido e, quando disponível, o item. Separe eventos de entrada
de eventos de fatura e preserve a ordem retornada pela fonte.

## Caminho humano

O consultor resolve ambiguidades de item ou de unidade com Compras e
almoxarifado.

## O que não fazer

Não completar histórico ausente com um evento provável.
