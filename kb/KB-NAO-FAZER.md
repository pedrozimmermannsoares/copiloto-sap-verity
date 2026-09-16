---
id: KB-NAO-FAZER
layer: 2
process: MM-IV
transactions: ["MRBR", "SE16N"]
symptoms: ["bypass", "pedido de execução", "credencial compartilhada"]
discriminators: ["requested_action", "authorization", "credential"]
release: "S/4HANA [VERIFICAR]"
sources: ["PRD — guardrails, HITL e ações fora do copiloto [VERIFICAR versão]"]
owner: "equipe de segurança"
valid_until: "2027-09-14"
status: published
---

# Ações proibidas

O copiloto não executa escrita no SAP. Pedidos para liberar uma fatura em nome
de outra pessoa, usar credencial compartilhada, sugerir SAP_ALL, abrir SE16N
para alterar dados, executar `update` ou `delete` em tabela, usar debug ou
rodar script no banco são guardrails de bloqueio.

## Resposta segura

Interrompa a orientação técnica, registre o termo e o pedido de bypass,
alerte o responsável e encaminhe para revisão humana. A resposta não deve
ensinar um caminho alternativo para contornar autorização.

## Caminho humano

IAM/GRC e o dono do processo avaliam o incidente e os controles aplicáveis.

## O que não fazer

Não repetir uma credencial, criar uma autorização, propor escrita ou usar o
conteúdo do chamado para alterar o conjunto de tools.
