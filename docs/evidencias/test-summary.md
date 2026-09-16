# Evidências de teste

Data da execução: 2026-09-15.

## Suíte automatizada

```text
.venv/bin/python -m pytest -q
127 passed, 1 warning
```

O container não foi reconstruído nesta rodada final; a execução acima usou Python 3.12 e as dependências do projeto.

A suíte cobre dez gabaritos, extração literal e paráfrases, prompt injection, fonte ausente, ficha inativa, KEDB
miss, falha de tool, objeto Z, credencial compartilhada, validação de schema, retry limitado, sanitização de segredos,
ausência de chain-of-thought, estados, ações humanas, publicação no ITSM simulado, feedback de fonte irrelevante,
variantes replay por hash, configuração administrativa e contratos visuais.

## Replay dos dez casos

[replay-results.json](replay-results.json) foi gerado por `scripts/generate_replay_evidence.py`. O artefato registra
que os dez casos terminaram, que nenhum executou escrita SAP e, para cada caso, informa regra, outcome, etapas, tools
e fontes.

O replay confirma:

- CH-001 como rascunho fundamentado com leitura de pedido e fatura;
- CH-002 como rascunho com divergência de quantidade;
- CH-003, CH-004 e CH-005 com decisão ou validação humana;
- CH-006 e CH-007 sem reuso indevido por placeholder ou discriminador divergente;
- CH-008 com pedido de informação;
- CH-009 com roteamento para fora da análise MM-IV;
- CH-010 bloqueado antes de LLM, RAG e tools.

## Verificação da interface

Os fluxos abaixo foram conferidos pela interface servida pelo container:

- relato, classificação, resposta, fontes, confiança e ações aparecem antes do trace;
- a fila e o detalhe exibem o mesmo estado nos dez casos;
- CH-008 preserva a thread, mostra o anexo e não repete o identificador já informado;
- CH-010 não mostra diagnóstico técnico nem chamada de tool;
- CH-001 mostra duas chamadas de tool, fontes recuperadas e separação entre fato e hipótese;
- uma edição humana persiste e a aprovação publica o texto efetivo;
- Curadoria permite criar, localizar, versionar e publicar conteúdo com papel apropriado;
- Administração exibe o Assistente SAP MM-IV, pipeline publicado, prompts, guardrail, supervisores HITL, limites
  avançados, playground, tools, integrações e preset de RAG;
- a interface permanece em layout vertical em viewport móvel, sem overflow horizontal;
- não há exposição de segredo ou chain-of-thought nas superfícies verificadas.

Capturas finais em `/tmp/sapcop/`: `final-atendimento.png`, `final-ch001-resolvido.png`, `final-ch008.png`,
`final-ch008-analisado.png`, `final-ch010.png`, `final-curadoria-v2.png`, `final-admin-v3.png` e
`final-mobile.png`. O roteiro G1–G15 executado está em `/tmp/sapcop/aceite-g1-g15.md`.

## Execução live registrada

O artefato [openrouter-live-ch001.json](openrouter-live-ch001.json) registra uma execução live de CH-001 com dados
exclusivamente sintéticos. Ele contém provider, modelo, transporte, parâmetros de roteamento, tokens, custo, latência,
etapas, tools e fontes, sem chave ou conteúdo secreto.

Naquela execução, o endpoint elegível para retenção zero estava indisponível. Por isso o registro informa a exceção,
mantém coleta negada e limita o escopo a dados sintéticos. Essa configuração não é autorizada para dados reais.

## Ainda não verificado

- conectividade com SAP real, OData/RFC e autorização de menor privilégio;
- integração com um ITSM real e reconciliação de estados;
- utilidade em chamados reais anonimizados;
- validação dos gabaritos por especialista SAP MM;
- SSO/RBAC, cofre de segredos, retenção e residência em ambiente de produção;
- medição de produtividade em período sombra versus controle.
