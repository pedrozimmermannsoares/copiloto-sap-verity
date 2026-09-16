---
id: KB-IV-002
layer: 2
process: MM-IV
transactions: ["ME23N", "MIGO", "MIRO", "MIR4", "MIR7"]
symptoms: ["fluxo pedido entrada fatura", "documentos do 3-way match"]
discriminators: ["purchase_order", "goods_receipt", "invoice"]
release: "S/4HANA [VERIFICAR]"
sources: ["https://help.sap.com/docs/SAP_S4HANA_CLOUD/0e602d466b99490187fcbb30d1dc897c/2bedd663002149e1b8c03b8667845719.html"]
owner: "equipe MM-IV"
valid_until: "2027-09-14"
status: published
---

# Fluxo pedido → entrada → fatura

O pedido e seu histórico podem ser consultados em ME23N. A entrada de
mercadoria é conferida em MIGO e a fatura é tratada em MIRO, MIR4 ou MIR7,
conforme o cenário informado no chamado. Esses nomes descrevem pontos de
consulta do protótipo; não são autorização para executar uma transação.

## Pré-condições

O chamado precisa trazer ao menos um identificador que permita uma leitura
segura. Sem pedido, documento ou referência de fatura, o assistente faz uma
pergunta curta e deixa o caso aguardando o solicitante.

## Verificações

Primeiro compare pedido e histórico de entrada; depois compare a fatura. A
sequência não presume que uma entrada exista nem que um bloqueio seja causado
por preço. Qualquer diferença deve ser ligada à fonte correspondente.

## Caminho humano

O consultor pode revisar o rascunho. Aprovação financeira, fiscal ou alteração
no SAP continuam com o papel humano responsável.

## O que não fazer

Não inventar número de documento, mensagem ou valor ausente.
