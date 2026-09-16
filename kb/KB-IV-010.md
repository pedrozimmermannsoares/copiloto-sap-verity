---
id: KB-IV-010
layer: 2
process: MM-IV
transactions: ["MIRO", "MIR4"]
symptoms: ["saldo da fatura", "custos adicionais", "invoice balance"]
discriminators: ["invoice", "currency", "additional_costs", "exchange_rate"]
release: "S/4HANA [VERIFICAR]"
sources: ["https://help.sap.com/docs/SAP_S4HANA_CLOUD/0e602d466b99490187fcbb30d1dc897c/2bedd663002149e1b8c03b8667845719.html"]
owner: "equipe MM-IV"
valid_until: "2027-09-14"
status: published
---

# Composição do saldo da fatura

O valor de uma fatura deve ser lido junto com moeda e itens. Custos adicionais
ou câmbio podem alterar a interpretação de uma divergência, especialmente em
casos de importação. O protótipo não confirma a regra de cálculo para qualquer
cliente.

## Verificações

Registre a moeda do documento, os valores disponíveis e se houve custo adicional
ou câmbio informado. Itens não encontrados viram lacunas `[VERIFICAR]`.

## Caminho humano

Contas a Pagar e a área fiscal validam o documento e a interpretação financeira.

## O que não fazer

Não converter moeda, inventar taxa de câmbio ou aprovar diferença sem fonte.
