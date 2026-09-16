---
id: KB-IV-005
layer: 2
process: MM-IV
transactions: ["MIRO", "MIGO"]
symptoms: ["quantidade faturada maior que recebida", "quantity_variance"]
discriminators: ["purchase_order", "currency", "gr_based_iv", "goods_receipt_status"]
release: "S/4HANA [VERIFICAR]"
sources: ["https://help.sap.com/docs/SAP_ERP_SPV/98eed63ea3a544af84eb972dc68b0e84/4870b6531de6b64ce10000000a174cb4.html"]
owner: "equipe MM-IV"
valid_until: "2027-09-14"
status: published
---

# Desvio de quantidade

Quando a quantidade da fatura supera a quantidade de entrada observada, a
diferença precisa ser tratada antes de recomendar aprovação. O cálculo deve
mostrar quantidade pedida, recebida e faturada, cada uma com sua fonte.

## Pré-condições

Identifique pedido e fatura. Consulte o histórico do pedido para separar entrada
de mercadoria de fatura. A situação de recebimento parcial ou inexistente é um
discriminador, não uma conclusão sobre a causa.

## Verificações

Compare unidades e itens correspondentes. Se a unidade, item ou histórico não
forem conhecidos, registre a lacuna e peça confirmação ao responsável do
almoxarifado.

## Caminho humano

Almoxarifado e Contas a Pagar confirmam a entrega e a decisão de negócio.

## O que não fazer

Não sugerir ajuste de quantidade ou lançamento de entrada pelo copiloto.
