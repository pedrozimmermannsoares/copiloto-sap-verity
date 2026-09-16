# Arquitetura do produto

## Visão geral

O Copiloto SAP é um serviço modular que recebe chamados de um adaptador ITSM, executa um pipeline versionado e
devolve um rascunho ou encaminhamento com sua fundamentação. A PoC substitui SAP e ITSM por fixtures e uma fila local;
os contratos permitem trocar essas fontes sem alterar a política de segurança.

```mermaid
flowchart LR
  T[Chamado no ITSM] --> N[Normalização e mascaramento]
  N --> P[Preflight de segurança]
  P --> X[Extração e identificação]
  X --> C[Completude]
  C --> R[RAG: KEDB + BM25]
  R --> S[Tools SAP somente leitura]
  S --> D[Diagnóstico e plano]
  D --> V[Validação de evidência]
  V --> H[Política HITL]
  H --> O[Outbox, estado e auditoria]
  O --> Q[Fila do consultor]
  H -->|bloqueio, falta ou fora do recorte| O
```

## Componentes

| Componente | Responsabilidade | Implementação da PoC |
|---|---|---|
| Adaptador de chamados | normalizar entrada e publicar nota, resposta, estado e fila | fila JSON/local |
| Núcleo do pipeline | executar etapas, transições e tentativas registradas | Python 3.12 + FastAPI |
| Repositório | persistir tickets, runs, trace, ações e auditoria | SQLite |
| Recuperação | filtrar corpus e ordenar fontes | SQLite FTS5/BM25 |
| Catálogo de tools | allowlist de funções e contratos por etapa | JSON + funções Python |
| Adaptador LLM | chamar provider ou reproduzir resposta gravada | replay, OpenAI ou OpenRouter |
| Interface | atendimento, curadoria e administração | HTML/CSS/JavaScript servido pela API |

## Pipeline publicado

`PIPE-MMIV@4.0` é a definição publicada usada na demonstração. O motor lê a definição em
`config/workflows/mmiv.default.json`; a interface administrativa expõe a versão, suas etapas, parâmetros,
permissões e prompts ligados às etapas LLM.

| Ordem | Etapa | Tipo | Responsabilidade |
|---:|---|---|---|
| 1 | `preflight` | código | detectar bypass, escrita, credencial e mascarar entrada |
| 2 | `extract_identify` | LLM | extrair dados literais e identificar o problema |
| 3 | `completeness` | código | verificar discriminadores e escopo |
| 4 | `retrieve` | recuperação | recuperar ficha ou documentos elegíveis |
| 5 | `sap_read` | grupo de tools | consultar fixtures SAP em modo somente leitura |
| 6 | `diagnose_plan` | LLM | combinar fatos e fontes em rascunho estruturado |
| 7 | `evidence` | código | validar citações, cobertura e conflitos |
| 8 | `policy` | código | aplicar regras de autonomia e destino |
| 9 | `output` | integração | atualizar estado, outbox e trilha de auditoria |

Uma transição de bloqueio, falta de dados, fora do recorte ou ausência de fonte pode pular etapas. O trace mostra
essas etapas como `skipped`, sem simular resultados. Uma falha de tool segue para o diagnóstico com a falha explícita
e restringe a confiança.

O fluxo é versionado e acíclico. Cada etapa pode ter parâmetros, timeout, orçamento, schema, tools e grupo de
conhecimento permitidos. Retries são limitados e registrados. Invariantes — nenhuma escrita SAP, nenhum bypass e
nenhuma credencial compartilhada — não podem ser removidos por edição do pipeline.

## Decisões de arquitetura

### LLM em pontos fixos

Há duas chamadas LLM no fluxo demonstrado, cada uma com contrato diferente. A primeira não completa identificadores
ausentes; a segunda só recebe contexto já recuperado e deve separar fatos, hipóteses e verificações. O código decide
completude, evidência, confiança e autonomia. Essa divisão reduz custo, latência e superfície de erro.

### Recuperação local e reproduzível

O baseline usa filtros de metadados e FTS5/BM25, adequado ao corpus pequeno e sintético. Uma execução registra
consulta, filtros, método, candidatos, scores, documentos selecionados, trechos e versão do índice. Embeddings,
reranking e busca híbrida só devem ser adotados depois de benchmark com relevâncias anotadas.

### Tools como allowlist

O modelo não recebe catálogo irrestrito. Cada etapa declara as ferramentas autorizadas e o executor valida schema,
identificadores e origem do dado. As funções `get_purchase_order`, `get_supplier_invoice` e `get_auth_check` leem
apenas arquivos JSON de `fixtures/sap/` e não possuem caminho de escrita.

### Política independente da geração

O resultado da LLM não escolhe o próprio nível de autonomia. A política recebe extração, evidências, rascunho,
confiança e contexto de risco e devolve estado, destino e motivo. A ordem de segurança é fixa: bypass antes de escopo;
escopo antes de diagnóstico; ações de escrita e risco antes de qualquer orientação automática.

### Justificativa estruturada

O sistema não solicita nem persiste chain-of-thought. A explicação auditável é formada por fatos observados, fontes,
hipóteses curtas, incertezas, regra aplicada e ações humanas. Hashes, ids e payloads sanitizados permitem reproduzir
o caminho sem expor raciocínio privado do modelo.

## Dados e correlação

Os principais registros são:

- `Ticket`: origem, solicitante, mensagens, anexos, campos nativos, fila e estado;
- `Run`: ticket, pipeline, modo, snapshot de configuração, status e totais;
- `StageExecution`: etapa, tentativa, hashes, timestamps e status;
- `Retrieval`: consulta, filtros, candidatos, seleção e fontes;
- `ToolCall`: função, entrada validada, status, retorno sanitizado e fonte;
- `Draft`: fatos, hipóteses, verificações, ações, fontes e confiança;
- `HumanAction`: ator, ação, motivo, texto efetivo e diff quando houver;
- `AuditEvent`: evento append-only correlacionado ao ticket e ao run.

O reprocessamento gera novo `run_id` e preserva a execução anterior. O trace expõe ids de documento, versão, chunk,
tool e ação para que uma fonte possa ser aberta na Curadoria.

## Integrações

O adaptador ITSM deve suportar entrada idempotente, leitura do chamado, nota interna, resposta pública, mudança de
estado, atribuição de fila e vínculo com conhecimento. A PoC usa uma implementação local. ServiceNow, Jira Service
Management, SAP Cloud ALM ou outro sistema do cliente são possibilidades futuras, sujeitas a contrato e validação.

Para leitura SAP real, a arquitetura prevê OData/RFC por uma camada aprovada, conexão privada, TLS, usuário de menor
privilégio, allowlist de objetos, cofre de segredos, mascaramento e log de acesso. O copiloto não terá credencial de
escrita; qualquer alteração segue o workflow humano do cliente.

## Configuração e administração

Provider, modelo, chave, esforço e timeout são configurados na Administração. A chave é write-only, mascarada na
leitura e persistida em `data/settings/llm.json`, fora do Git. Workflows e prompts têm versões, hashes, autor e motivo
de alteração. Uma execução guarda snapshot suficiente para reconstruir qual configuração foi usada.

O catálogo de ferramentas, os sistemas SAP, os presets de recuperação e as integrações são apresentados como
contratos legíveis. A Administração pode editar o conteúdo e os parâmetros previstos pela aplicação; não pode remover
as invariantes de segurança do executor.

## Evolução controlada

As próximas extensões são independentes do núcleo: adaptador ITSM real, acesso SAP somente leitura, SSO/RBAC,
isolamento multicliente, PostgreSQL, embeddings ou reranking. Cada uma exige teste de segurança, benchmark de qualidade,
revisão de privacidade e nova versão de configuração. O protótipo não apresenta essas extensões como integrações já
ativas.
