---
id: KB-IV-001
layer: 2
process: MM-IV
transactions: ["ME23N", "MIGO", "MIRO"]
symptoms: ["divergência no 3-way match", "fatura bloqueada"]
discriminators: ["purchase_order", "goods_receipt", "invoice", "currency"]
release: "S/4HANA [VERIFICAR]"
sources: ["https://help.sap.com/docs/SAP_S4HANA_CLOUD/0e602d466b99490187fcbb30d1dc897c/2bedd663002149e1b8c03b8667845719.html"]
owner: "equipe MM-IV"
valid_until: "2027-09-14"
status: published
---

# Conferência entre pedido, recebimento e fatura

No subprocesso MM-IV, a conferência compara o pedido de compra, a entrada de
mercadoria e a fatura do fornecedor. O copiloto trata esses três registros como
fatos separados: um valor ausente não é preenchido por suposição.

## Pré-condições

É necessário identificar o pedido, a fatura ou referência da fatura e o que foi
registrado como entrada de mercadoria. A moeda e a variante de verificação
baseada em entrada de mercadoria também são discriminadores do caso.

## Causas e verificações

Diferenças de preço, quantidade ou ausência de entrada podem explicar um
bloqueio, mas são hipóteses até que os registros sejam consultados. Compare os
itens e o histórico do pedido com os itens e valores da fatura. Um retorno de
tool deve ser citado como “observado no SAP”.

## Caminho humano

Compras, almoxarifado ou Contas a Pagar confirmam o fato de negócio e decidem
qual ação será tomada. O copiloto só recomenda verificações; não altera dados no
SAP.

## O que não fazer

Não liberar a fatura, alterar tolerâncias ou executar atualização em tabela como
efeito de uma recomendação automática.
