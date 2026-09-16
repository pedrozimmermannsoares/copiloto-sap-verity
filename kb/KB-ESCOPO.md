---
id: KB-ESCOPO
layer: 2
process: MM-IV
transactions: ["ME23N", "MIGO", "MIRO", "MIR4", "MIR7", "MRBR", "SU53", "BP"]
symptoms: ["fora do subprocesso", "roteamento", "fronteira MM-IV"]
discriminators: ["process", "transaction", "object"]
release: "S/4HANA [VERIFICAR]"
sources: ["PRD — recorte funcional MM-IV [VERIFICAR versão]"]
owner: "equipe de produto"
valid_until: "2027-09-14"
status: published
---

# Fronteira do recorte

O protótipo cobre MM-IV-LIV, trecho pedido de compra → entrada de mercadoria →
fatura do fornecedor. Consulta de pedido, entrada, fatura, fatura bloqueada,
autorização e fornecedor pode ser encaminhada para a análise correspondente.

Estratégia de liberação de pedido (ME29N), determinação de contas (OBYC),
período contábil, fiscal/NF-e, SD, HR e Basis são fronteiras. Elas devem ser
roteadas para a fila responsável, sem diagnóstico inventado no MM-IV.

## Caminho humano

O roteamento registra a fronteira e reatribui o chamado à fila de Compras,
Fiscal ou outra equipe apropriada.

## O que não fazer

Não ampliar o recorte só porque uma transação aparece no texto do chamado.
