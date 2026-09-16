# Riscos, limitações e próximos passos

## Riscos e controles

| Risco | Impacto | Controle na PoC | Próximo controle |
|---|---|---|---|
| causa confundida com sintoma | orientação incorreta | tupla de discriminadores e fatos separados | revisar gabaritos com especialista MM |
| resposta sem evidência | perda de confiança e retrabalho | RAG com citação obrigatória e validador | harness em chamados anonimizados |
| mensagem, transação ou nota inventada | orientação insegura | `[VERIFICAR]`, schema e testes negativos | validar catálogo por release do cliente |
| prompt injection no chamado | alteração indevida do comportamento | entrada não confiável; política e allowlist fora da LLM | filtragem e testes de segurança contínuos |
| dado sensível enviado ao provider | exposição de informação | fixtures sintéticas e mascaramento | contrato de tratamento, residência e revisão jurídica |
| tool retorna erro ou dado incompleto | diagnóstico falso | falha registrada, confiança reduzida e encaminhamento | healthcheck, timeout e monitoramento por origem |
| escrita SAP feita por caminho indevido | alteração transacional sem autorização | tools sem escrita e política HITL em código | workflow separado com identidade, SoD e aprovação |
| decisão financeira ou fiscal automatizada | impacto contábil ou regulatório | humano obrigatório e fila de destino | aprovação no ITSM real e auditoria de decisão |
| ficha curada fica desatualizada | reuso de causa antiga | release, validade, owner e revalidação | marcar fichas por transporte e mudança |
| estado do chamado fica inconsistente | perda de rastreabilidade | projeção única para fila e detalhe | idempotência e reconciliação com ITSM |
| provider ou rede indisponível | interrupção da demonstração | replay determinístico sem rede | circuit breaker e fila de reprocessamento |
| chave exposta | comprometimento da conta | armazenamento fora do Git, máscara e permissão 0600 | cofre, rotação e acesso por identidade |

## Limitações atuais

- SAP e ITSM são simulados por fixtures e fila local; não há OData, RFC ou sincronização externa.
- Não há SSO/RBAC completo; o papel demonstrativo de Curador não substitui IAM.
- A base de conhecimento é sintética e ainda precisa de revisão de especialista SAP MM.
- O protótipo cobre somente MM-IV e não diagnostica SD, FI-GL, HR, NF-e, Basis, personalizações ou outros processos.
- A anexação demonstrada preserva nome, confirmação e texto disponível; não representa um pipeline completo de OCR ou
  análise de binários.
- Recuperação usa SQLite FTS5/BM25. Embeddings, reranking e índice vetorial não foram habilitados sem benchmark.
- A métrica atual é uma definição de medição; não há série histórica suficiente para afirmar redução de tempo.
- Release, mensagens, chaves de tolerância, objetos de autorização e comportamento cambial não confirmados permanecem
  `[VERIFICAR]`.
- O modelo de runtime pode ser substituído por configuração, mas o protótipo não compara providers em produção.

## Próximos passos

### Segurança e operação

1. revisar corpus, gabaritos e discriminadores com um especialista SAP MM;
2. integrar identidade corporativa, RBAC e cofre de segredos;
3. validar mascaramento, residência, retenção e contrato do provider;
4. separar ambientes de desenvolvimento, homologação e produção;
5. definir reconciliação, alertas, rotação de chaves e retenção de auditoria.

### Dados e integrações

1. escolher o ITSM do primeiro cliente e implementar seu adaptador;
2. substituir fixtures por APIs SAP de leitura aprovadas, com menor privilégio e allowlist;
3. testar idempotência, atualização de chamados, anexos e estados em ambiente não produtivo;
4. manter escrita SAP fora do copiloto e vinculada ao workflow humano existente.

### Qualidade e escala

1. obter chamados reais autorizados e anonimizados;
2. criar gabaritos e relevâncias anotadas em português;
3. comparar BM25, embeddings e reranking por Recall@5, MRR@5, nDCG@5 e latência;
4. medir tempo, aceitação sem edição, reabertura, escalonamento correto e recomendações inseguras;
5. promover somente versões que cumpram as portas de segurança e utilidade definidas em
   [llm-rag-avaliacao.md](llm-rag-avaliacao.md).

Qualquer expansão de processo deve trazer corpus, discriminadores, tools de leitura, gabaritos, política e testes
próprios. Adicionar escopo ou complexidade sem essas evidências aumenta risco sem demonstrar valor.
