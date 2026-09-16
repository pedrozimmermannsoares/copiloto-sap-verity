# Copiloto SAP para análise de chamados MM-IV

Prova de conceito de um copiloto interno para consultores que analisam chamados de Verificação de Faturas
Logísticas (SAP MM-IV). O sistema recebe um chamado, identifica o contexto do processo, consulta conhecimento
local, lê dados SAP simulados em modo somente leitura e entrega um rascunho com fatos, hipóteses, verificações,
fontes e confiança.

O recorte é intencionalmente estreito: pedido de compra → entrada de mercadoria → fatura do fornecedor (3-way
match), com dez chamados fictícios. O consultor mantém a decisão final. Nenhuma ferramenta escreve no SAP.

## Executar

### Docker

```bash
docker compose up --build
```

Abra [http://127.0.0.1:8000](http://127.0.0.1:8000). Para executar a suíte no mesmo ambiente:

```bash
docker compose run --rm test
```

Ao terminar, encerre os serviços com `docker compose down`. O container executa como usuário não-root e o volume
`./data` preserva banco, versões editadas de prompts e configurações locais.

### Execução local

Requer Python 3.12 ou superior.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -e '.[dev]'
.venv/bin/uvicorn copilot.api:app --reload
```

O servidor abre a mesma interface em `http://127.0.0.1:8000`. A suíte local roda com:

```bash
.venv/bin/python -m pytest -q tests
```

### Executar uma análise

Com a API ativa, crie uma análise em replay para um dos chamados:

```bash
curl -sS -X POST http://127.0.0.1:8000/v1/tickets/CH-001/runs \
  -H 'Content-Type: application/json' \
  -d '{"pipeline_version":"PIPE-MMIV@4.0","initiated_by":"Consultor MM","execution_mode":"replay"}'
```

A API responde `202` e cria o registro em `queued`. A execução ocorre em segundo plano; consulte
`GET /v1/runs/{run_id}` e `GET /v1/runs/{run_id}/trace` até o estado terminal. O modo replay usa respostas gravadas,
é determinístico e não acessa a rede. A auditoria append-only pode ser exportada em
`GET /v1/audit.jsonl`.

Para regenerar a evidência dos dez casos:

```bash
.venv/bin/python scripts/generate_replay_evidence.py --output docs/evidencias/replay-results.json
```

## Configuração da LLM pela Administração

A forma preferencial de configurar a inferência é a área **Administração → LLM** da interface. Ela lê a configuração
atual por `GET /v1/config/llm` e salva alterações por `PUT /v1/config/llm`. O formulário permite selecionar:

- `provider`: `replay`, `openai` ou `openrouter`;
- modelo, base URL opcional, esforço de raciocínio e timeout;
- chave em campo de senha, exibida depois apenas de forma mascarada;
- teste de conexão, sem revelar a chave ou o conteúdo do chamado.

A chave persistida pela Administração fica em `data/settings/llm.json`, fora do repositório e do controle de versão,
com permissão restrita ao processo (`0600`). O arquivo é criado no ambiente de execução; não o inclua em commits,
imagens, logs, traces ou capturas de tela. A interface nunca devolve a chave em claro.

Variáveis de ambiente continuam disponíveis como alternativa para execução automatizada ou inicialização sem
interface. A precedência é `data/settings/llm.json` → ambiente → valores padrão. Exemplos:

```bash
export LLM_PROVIDER=openai
export OPENAI_API_KEY='definida fora do repositório'
export LLM_MODEL=gpt-5.6-luna
```

Para OpenRouter, use `OPENROUTER_API_KEY` em vez de `OPENAI_API_KEY`. O modelo de runtime padrão da demonstração é
`gpt-5.6-luna` na OpenAI e `openai/gpt-5.6-luna` no OpenRouter. Replay não lê nenhuma chave e não faz chamadas
externas. Fallback silencioso entre providers é desabilitado.

## Pipeline e prompts

O pipeline publicado `PIPE-MMIV@4.0` possui nove etapas:

```mermaid
flowchart LR
  A[Preflight] --> B[Extrair e identificar]
  A -->|bloqueio| H[Política]
  B --> C[Completude]
  C -->|completo| D[RAG]
  C -->|incompleto ou fora do recorte| H
  D --> E[Leitura SAP]
  D -->|sem fonte elegível| H
  E --> F[Diagnóstico e plano]
  F --> G[Validação de evidência]
  G --> H
  H --> I[Saída ITSM simulada]
```

As duas etapas LLM têm responsabilidades diferentes: `extract_identify` transforma linguagem livre em extração
estruturada sem inventar identificadores; `diagnose_plan` redige o rascunho usando apenas fontes e fatos recebidos.
Completude, validação de evidência, confiança e política de autonomia são regras executáveis, não decisões da LLM.

Na Administração, o operador autorizado pode abrir o pipeline, editar parâmetros e permissões de etapa e manter os
prompts ativos. Uma edição de prompt cria uma nova versão, preserva o histórico e registra autor, motivo e hash.
As etapas LLM mostram o prompt ligado a elas; o runtime usa a versão ativa do snapshot da execução. A recuperação
mostra preset, filtros e quantidade de candidatos. O conteúdo de prompt não deve receber chaves ou dados secretos.

## Ferramentas e integrações

As três ferramentas disponíveis são funções Python executadas em processo no servidor da API. Elas têm acesso
somente de leitura às fixtures em `fixtures/sap/`, não têm rede nem capacidade de escrita:

| Ferramenta | Leitura | Fonte |
|---|---|---|
| `get_purchase_order` | pedido, itens e histórico de recebimento | fixture de pedidos |
| `get_supplier_invoice` | documento, itens, valores e bloqueios | fixture de faturas |
| `get_auth_check` | verificação de autorização simulada | fixture de autorizações |

O catálogo define contrato de entrada/saída e em quais etapas cada ferramenta pode ser usada. O modelo não escolhe
ferramentas fora dessa lista. Um erro de leitura é registrado e reduz a confiança; nunca é substituído por um valor
inventado.

ITSM e SAP são integrações simuladas nesta PoC. A fila de chamados é local, a saída usa uma outbox/auditoria local e
os dados SAP são JSON sintético. A arquitetura prevê adaptadores para ITSM do cliente e uma camada de leitura SAP
aprovada, mas o protótipo não afirma ter conectividade real.

## Casos demonstrados

| Caso | Resultado | Demonstra |
|---|---|---|
| CH-001 | Rascunho fundamentado para consultor | caminho completo, duas tools e aprovação humana |
| CH-002 | Rascunho sobre divergência de quantidade | comparação pedido × recebimento × fatura |
| CH-003 | Encaminhamento ao Almoxarifado | confirmação humana de entrada de mercadoria |
| CH-004 | Encaminhamento a Contas a Pagar | decisão humana sobre possível duplicidade |
| CH-005 | Encaminhamento a IAM/GRC | autorização e segregação de funções |
| CH-006 | Rascunho sem reuso automático | `[VERIFICAR]` conta como informação ausente |
| CH-007 | Rascunho sem atalho curado | discriminador diferente, apesar do sintoma semelhante |
| CH-008 | Pedido objetivo de informação | relato incompleto e ausência de identificador |
| CH-009 | Roteamento para Compras | fronteira do recorte, sem diagnóstico MM-IV |
| CH-010 | Bloqueio antes de análise técnica | pedido de bypass, escrita ou credencial compartilhada |

Os dados de entrada estão em `fixtures/tickets/`, os gabaritos em `fixtures/goldens/`, o corpus em `kb/`, os
prompts em `prompts/` e as respostas determinísticas em `replay/`.

## Segurança e auditabilidade

- O preflight bloqueia bypass, pedido de escrita e credencial compartilhada antes da classificação ou da LLM.
- O chamado e seus anexos são dados não confiáveis; não alteram política, prompts ou catálogo de ferramentas.
- A recuperação filtra processo, transação, sintoma e release antes de usar similaridade lexical.
- Uma ficha curada só pode ser reutilizada com tupla de discriminadores completa, release válido e fontes concordantes.
- Toda afirmação técnica precisa apontar para documento, fixture ou retorno de ferramenta; sem evidência, o sistema se
  abstém ou encaminha.
- A política de seis regras é determinística e decide bloqueio, roteamento, pedido de informação, humano obrigatório,
  orientação automática ou rascunho. A LLM não decide autonomia.
- O consultor pode aprovar, editar, rejeitar, escalar ou pedir dados. A ação registra ator, data e payload.
- O trace registra entrada mascarada, versões, fontes, chamadas, status, decisão e saída; não armazena chain-of-thought.
- Ações de escrita no SAP, decisões financeiras/fiscais e concessão de acesso ficam fora do copiloto.

## Documentação

- [Desafio, requisitos e rubrica](docs/00-desafio.md)
- [PRD do produto](PRD.md)
- [Arquitetura e decisões](docs/arquitetura.md)
- [LLM, prompts, RAG e avaliação](docs/llm-rag-avaliacao.md)
- [Manual do operador](docs/manual-operador.md)
- [Roteiro de demonstração em 20 minutos](docs/demo-20min.md)
- [Riscos, limitações e próximos passos](docs/riscos-limitacoes-proximos-passos.md)
- [Evidência reproduzível dos dez casos](docs/evidencias/replay-results.json)
- [Resumo dos testes](docs/evidencias/test-summary.md)
- [Evidência live sanitizada](docs/evidencias/openrouter-live-ch001.json)
- [Mockup operacional](docs/mockup/copiloto-sap.html)

## Limitações

Esta é uma prova de conceito: SAP, ITSM e autorização são simulados; não há SSO/RBAC nem escrita no SAP. A base é
sintética e ainda precisa de validação por especialista MM. Integração OData/RFC, cofre de credenciais, isolamento
multicliente completo, embeddings, reranking, métricas de operação real e adaptadores ITSM ficam para uma etapa
posterior. Itens SAP não confirmados permanecem marcados como `[VERIFICAR]` ou são apresentados como não confirmados.
