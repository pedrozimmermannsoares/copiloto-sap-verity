---
id: KB-IV-013
layer: 2
process: MM-IV
transactions: ["MIRO", "MIR4"]
symptoms: ["fatura em moeda estrangeira", "importação em USD"]
discriminators: ["currency", "exchange_rate", "additional_costs", "order_type"]
release: "S/4HANA [VERIFICAR]"
sources: ["https://help.sap.com/docs/SAP_S4HANA_CLOUD/0e602d466b99490187fcbb30d1dc897c/2bedd663002149e1b8c03b8667845719.html"]
owner: "equipe MM-IV"
valid_until: "2027-09-14"
status: review
---

# Faturas em moeda estrangeira

Moeda estrangeira, câmbio e custos adicionais podem mudar a interpretação de
uma comparação de preço. Este documento está em revisão e não é elegível para
uma orientação categórica ou para reuso da ficha curada de pedido padrão em
BRL.

## Verificações

Registre a moeda do documento e peça a validação de câmbio e custos adicionais
por Contas a Pagar. Se a recuperação só encontrar esta fonte, rebaixe a
confiança e encaminhe ao consultor.

## Caminho humano

Contas a Pagar e Compras decidem a regra aplicável ao pedido de importação.

## O que não fazer

Não tratar uma fatura em USD como equivalente a uma ficha em BRL.
