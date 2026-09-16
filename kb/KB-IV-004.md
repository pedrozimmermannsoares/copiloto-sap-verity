---
id: KB-IV-004
layer: 2
process: MM-IV
transactions: ["MIRO", "MRBR"]
symptoms: ["tolerância de bloqueio", "limite de desvio"]
discriminators: ["currency", "tolerance_key", "order_type", "organizational_scope"]
release: "S/4HANA [VERIFICAR]"
sources: ["https://help.sap.com/docs/SAP_S4HANA_CLOUD/0e602d466b99490187fcbb30d1dc897c/2bedd663002149e1b8c03b8667845719.html"]
owner: "equipe MM-IV"
valid_until: "2027-09-14"
status: published
---

# Tolerâncias

O cenário pode comparar um desvio observado com uma tolerância configurada.
Este corpus não confirma a chave técnica, a tabela, o objeto de autorização ou
o customizing que implementa essa regra. Esses detalhes devem aparecer como
`[VERIFICAR]` até que um especialista ou documento confiável os confirme.

## Verificações

Registre os valores usados no cálculo, a moeda, o tipo de pedido e o escopo
organizacional. Em caso de conflito entre documentos, suspenda a conclusão e
peça revisão humana.

## Caminho humano

O dono funcional confirma a regra vigente. A pessoa autorizada decide qualquer
alteração de configuração.

## O que não fazer

Não inventar uma chave, percentual padrão ou SAP Note.
