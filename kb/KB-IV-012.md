---
id: KB-IV-012
layer: 2
process: MM-IV
transactions: ["ME23N", "MIGO", "MIRO", "MRBR", "ME29N"]
symptoms: ["transação fora do recorte", "objeto ou customizing fora do recorte"]
discriminators: ["transaction", "object", "process_boundary"]
release: "S/4HANA [VERIFICAR]"
sources: ["PRD — fronteiras de MM-IV e roteiro [VERIFICAR versão]"]
owner: "equipe MM-IV"
valid_until: "2027-09-14"
status: published
---

# Solicitações fora do escopo de faturas

O recorte cobre a verificação de faturas logísticas no caminho pedido → entrada
→ fatura. Uma solicitação sobre estratégia de liberação de pedido, como ME29N,
é uma fronteira de roteamento para Compras, não um diagnóstico de fatura.

## Verificações

Classifique o pedido pelo processo declarado, não apenas pelo nome da transação.
Objetos customizados ou fora do catálogo devem ir para revisão humana N2.

## Caminho humano

A fila proprietária do processo recebe o chamado com o fato observado e o
motivo do roteamento.

## O que não fazer

Não afirmar que uma fronteira é causa de erro no MM-IV.
