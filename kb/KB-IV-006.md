---
id: KB-IV-006
layer: 2
process: MM-IV
transactions: ["MRBR"]
symptoms: ["fatura bloqueada", "liberação de fatura bloqueada"]
discriminators: ["invoice", "currency", "block_reason", "authorization"]
release: "S/4HANA [VERIFICAR]"
sources: ["https://help.sap.com/docs/SAP_S4HANA_CLOUD/0e602d466b99490187fcbb30d1dc897c/74497657a11a0522e10000000a44147b.html"]
owner: "equipe MM-IV"
valid_until: "2027-09-14"
status: published
---

# Liberação de faturas bloqueadas

MRBR é tratado no protótipo como ponto de consulta e decisão humana sobre
faturas bloqueadas. O motivo do bloqueio deve ser observado na fatura e
relacionado ao pedido, à entrada e à regra de negócio. Uma recomendação não
executa liberação.

## Verificações

Confirme o documento da fatura, motivo ou status observado e usuário que pede a
ação. Se a ação for financeira, fiscal ou de autorização, classifique-a como
humana obrigatória.

## Caminho humano

Contas a Pagar ou o aprovador funcional revisa o dossiê. IAM/GRC revisa falta
de autorização e segregação de funções.

## O que não fazer

Não liberar em nome do solicitante, compartilhar credencial ou transformar uma
consulta em escrita.
