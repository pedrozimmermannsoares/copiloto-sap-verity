---
id: KB-IV-009
layer: 2
process: MM-IV
transactions: ["MIRO", "MIR7"]
symptoms: ["possível fatura duplicada", "duplicate_invoice"]
discriminators: ["invoice_reference", "invoice_date", "amount", "currency"]
release: "S/4HANA [VERIFICAR]"
sources: ["https://help.sap.com/docs/SAP_ERP_SPV/98eed63ea3a544af84eb972dc68b0e84/a971b6531de6b64ce10000000a174cb4.html"]
owner: "equipe MM-IV"
valid_until: "2027-09-14"
status: published
---

# Checagem de possível fatura duplicada

Uma referência, data, valor e moeda que coincidam com documento anterior são
sinais para revisão de duplicidade. A coincidência não é uma decisão final:
Contas a Pagar deve validar a documentação comercial.

## Verificações

Consulte a fatura pelo documento ou referência, compare os campos disponíveis e
registre exatamente quais coincidências foram observadas. Se uma comparação não
for possível, registre a ausência.

## Caminho humano

Contas a Pagar decide se existe duplicidade e qual tratamento aplicar.

## O que não fazer

Não rejeitar, cancelar ou pagar uma fatura automaticamente.
