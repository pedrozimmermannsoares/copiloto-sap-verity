---
id: KB-IV-003
layer: 2
process: MM-IV
transactions: ["MIRO", "MRBR"]
symptoms: ["bloqueio por desvio de preço", "invoice_price_variance_block"]
discriminators: ["currency", "tolerance_key", "order_type", "gr_based_iv", "goods_receipt_status", "organizational_scope"]
release: "S/4HANA [VERIFICAR]"
sources: ["https://help.sap.com/docs/SAP_S4HANA_CLOUD/0e602d466b99490187fcbb30d1dc897c/2bedd663002149e1b8c03b8667845719.html"]
owner: "equipe MM-IV"
valid_until: "2027-09-14"
status: published
---

# Bloqueio de fatura por desvio de preço

Uma diferença entre o preço do pedido e o preço faturado pode bloquear a
fatura. A conclusão exige comparar os itens dos dois documentos e observar a
moeda do documento. Percentuais informados pelo solicitante são fatos do
chamado, não prova de que uma regra foi disparada.

## Pré-condições

Para usar uma ficha curada, a consulta deve informar transação, sintoma
canônico, release e todos os discriminadores: moeda, chave de tolerância,
tipo de pedido, variante GR-based IV, status da entrada e escopo
organizacional. A chave exata de tolerância permanece `[VERIFICAR]` no
protótipo.

## Verificações

Consulte pedido e fatura, recalcule a diferença a partir dos valores observados
e confira a entrada de mercadoria. Se qualquer discriminador faltar ou divergir,
use documentação como hipótese e envie para revisão do consultor.

## Caminho humano

Compras e Contas a Pagar decidem a correção e eventual liberação. A ficha não
autoriza operação automática no SAP.

## O que não fazer

Não usar uma ficha de preço apenas porque o título do chamado é parecido.
