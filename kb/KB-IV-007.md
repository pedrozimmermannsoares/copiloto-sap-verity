---
id: KB-IV-007
layer: 2
process: MM-IV
transactions: ["MIRO", "MIGO", "ME23N"]
symptoms: ["item sem entrada de mercadoria", "GR-based IV"]
discriminators: ["purchase_order", "gr_based_iv", "goods_receipt_status", "invoice"]
release: "S/4HANA [VERIFICAR]"
sources: ["https://help.sap.com/docs/SAP_S4HANA_CLOUD/0e602d466b99490187fcbb30d1dc897c/2bedd663002149e1b8c03b8667845719.html"]
owner: "equipe MM-IV"
valid_until: "2027-09-14"
status: published
---

# Verificação baseada em entrada de mercadoria

Se o item usa verificação baseada em entrada de mercadoria, a existência e o
status da entrada são essenciais para analisar a fatura. O assistente não
presume que uma entrada foi feita: deve consultar o histórico ou pedir a
confirmação do almoxarifado.

## Verificações

Compare o item do pedido, o histórico de MIGO e o item da fatura em MIRO. Um
histórico vazio é um fato da consulta; a explicação de por que a entrada não
existe é uma hipótese separada.

## Caminho humano

O almoxarifado confirma recebimento. Contas a Pagar decide como tratar a fatura.

## O que não fazer

Não criar entrada de mercadoria nem contornar a exigência pelo copiloto.
