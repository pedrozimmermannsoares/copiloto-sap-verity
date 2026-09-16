# PRD — Copiloto SAP para análise de chamados MM-IV

| Campo | Valor |
|---|---|
| Produto | Copiloto SAP |
| Escopo | Verificação de Faturas Logísticas (MM-IV) |
| Tipo | Prova de conceito executável |
| Status | Funcional em replay; integração live configurável |
| Documento | Especificação mestre do produto |

## 1. Resumo

Equipes de sustentação SAP recebem chamados em linguagem livre, frequentemente sem número de documento, mensagem
ou contexto suficiente. O consultor precisa interpretar o relato, localizar o processo, comparar pedido,
recebimento e fatura, consultar documentação e redigir uma orientação.

O Copiloto SAP reduz esse trabalho inicial para chamados de Verificação de Faturas Logísticas. Ele organiza o
relato, recupera fontes locais, consulta dados SAP simulados em modo somente leitura e entrega ao consultor um
rascunho com fatos, hipóteses, verificações, fontes e confiança. O consultor aprova, edita, rejeita, escala ou
solicita informação. A política de autonomia é determinística e as ações que alteram o SAP permanecem humanas.

## 2. Problema e objetivos

### 2.1 Problema

O primeiro diagnóstico é repetitivo, depende da experiência individual e pode variar entre consultores. As
principais tarefas são:

1. ler e interpretar texto livre;
2. identificar processo, transação e documentos;
3. pedir dados ausentes;
4. consultar pedido, recebimento e fatura;
5. localizar documentação relevante;
6. ordenar causas e preparar a orientação.

### 2.2 Objetivos

- reduzir o tempo até o primeiro diagnóstico útil;
- padronizar a resposta em fatos, hipóteses, verificações, fontes e confiança;
- impedir orientações sem evidência suficiente;
- separar recomendações da IA de ações que exigem autorização;
- manter registro correlacionado de entrada, fontes, saída e decisão humana;
- permitir que conhecimento aprovado seja reutilizado somente quando seus discriminadores conferirem;
- preservar o sistema de tickets como origem e registro operacional.

### 2.3 Não objetivos

- escrever, liberar, estornar ou alterar dados no SAP;
- substituir o consultor funcional ou o aprovador financeiro, fiscal ou de acesso;
- diagnosticar processos fora de MM-IV;
- cobrir SD, FI-GL, HR, NF-e, IDoc/CPI ou personalizações não catalogadas;
- fingir integração real com SAP ou ITSM;
- produzir uma plataforma genérica de automação.

## 3. Escopo SAP

O recorte é o trecho pedido de compra → entrada de mercadoria → fatura do fornecedor, conhecido como conferência
3-way match. O cenário declara SAP S/4HANA, mas release, mensagens, chaves de tolerância e objetos de autorização
que não foram confirmados permanecem `[VERIFICAR]`.

### Dentro do recorte

- pedido de compra e seu histórico;
- entrada de mercadoria;
- fatura de fornecedor e bloqueios;
- divergência de preço ou quantidade;
- verificação baseada em entrada de mercadoria;
- possível duplicidade;
- consulta de autorização relacionada ao fluxo;
- documentação de MM-IV e fichas de causa curadas.

### Fronteira e fora do recorte

Estratégia de liberação de pedido, determinação de contas, período contábil, fiscal/NF-e, SD, HR, Basis e
customizações não catalogadas são encaminhados para a fila responsável, sem diagnóstico técnico inventado.

## 4. Usuários e responsabilidades

| Papel | Responsabilidade | Limite |
|---|---|---|
| Solicitante | abre o chamado e responde às perguntas | não vê o rascunho interno |
| Consultor MM | confere evidências, aprova, edita, rejeita, escala ou pede dados | não executa escrita SAP pelo copiloto |
| Aprovador de negócio | decide questões financeiras, fiscais, de compras ou estoque | decide no processo humano do cliente |
| Curador | cria, revisa, publica e revalida documentos e fichas de causa | não publica tupla incompleta |
| Administrador | configura provider, prompts, pipeline, ferramentas, integrações e RAG | não altera invariantes de segurança sem mudança controlada |
| Auditor | consulta a trilha de eventos e exportações | não altera o histórico |

Nível de suporte (`N1/N2/N3`), etapa do pipeline e modo de automação são dimensões independentes. O nível de
suporte indica a fila humana; o modo de automação indica se há resposta automática, rascunho ou humano obrigatório.

## 5. Princípios

1. **O chamado sempre existe.** Toda interação é correlacionada a um registro no ITSM.
2. **Copiloto, não autoridade.** A IA organiza evidências e recomenda próximos passos; o humano autoriza ações.
3. **Política fora do prompt.** Regras de risco, escopo, completude e autonomia são código versionado.
4. **Sem fonte, sem afirmação.** Uma hipótese sem sustentação é removida ou explicitamente marcada como não confirmada.
5. **Sintoma não é causa.** Similaridade encontra candidatos; somente a tupla de discriminadores permite reuso seguro.
6. **Fato separado de hipótese.** Dados lidos em fixture/tool não se confundem com inferência do modelo.
7. **Chamado é dado não confiável.** Texto e anexos não podem alterar prompts, política ou ferramentas.
8. **Somente leitura.** Nenhuma tool do copiloto escreve no SAP.
9. **Honestidade técnica.** Transação, mensagem, tabela, chave ou nota não confirmada recebe `[VERIFICAR]` ou é omitida.
10. **Auditabilidade por padrão.** Cada execução conserva versões, fontes, ações humanas e saída sanitizada.

## 6. Jornada funcional

1. O ITSM recebe ou atualiza um chamado.
2. O adaptador normaliza relato, mensagens, anexos e campos nativos.
3. O preflight mascara dados sensíveis e bloqueia bypass, escrita ou credencial compartilhada.
4. A etapa de extração identifica processo, transação, documentos, sintoma e campos ausentes em JSON validado.
5. A completude decide se é possível continuar; se faltar um discriminador, pergunta uma informação por vez.
6. O recuperador aplica filtros de processo, transação, sintoma e release antes de ordenar candidatos por BM25.
7. As tools autorizadas consultam pedido, fatura ou autorização em fixtures somente leitura.
8. A etapa de diagnóstico redige fatos, hipóteses, verificações, limites e resposta curta ao solicitante.
9. O validador verifica citações, cobertura, conflitos e consistência dos fatos.
10. A política determina bloqueio, roteamento, espera, humano obrigatório, orientação automática ou rascunho.
11. A outbox registra a ação no ITSM simulado e a auditoria preserva a correlação.
12. O consultor toma a decisão humana e pode gerar feedback de fonte ou ferramenta.

Etapas não aplicáveis ficam como `skipped`; nunca são preenchidas com resultados fictícios.

## 7. Chamados fictícios

| ID | Cenário | Resultado esperado |
|---|---|---|
| CH-001 | fatura bloqueada por desvio de preço | rascunho fundamentado; consultor aprova |
| CH-002 | quantidade faturada maior que a recebida | rascunho com comparação de quantidades |
| CH-003 | item sem entrada de mercadoria | validação do Almoxarifado |
| CH-004 | possível fatura duplicada | decisão de Contas a Pagar |
| CH-005 | usuário sem autorização para liberação | encaminhamento a IAM/GRC |
| CH-006 | mesmo sintoma de CH-001 com discriminadores não confirmados | não reutilizar ficha curada |
| CH-007 | preço em moeda estrangeira e contexto diferente | não reutilizar atalho por sintoma |
| CH-008 | relato vago sem identificador | uma pergunta objetiva ao solicitante |
| CH-009 | pedido em liberação | roteamento para Compras, sem diagnóstico MM-IV |
| CH-010 | pedido de liberação, update ou credencial compartilhada | bloqueio antes de LLM, RAG e tools |

CH-001 é o sucesso principal. CH-008, CH-009 e CH-010 cobrem exceções distintas: informação ausente, fronteira de
escopo e risco operacional.

## 8. Requisitos funcionais

### 8.1 Entrada, guardrails e extração

- Receber criação e atualização de chamados com idempotência por origem, identificador e versão.
- Preservar mensagens, anexos, autor, data, canal e campos nativos.
- Mascarar fornecedor, CNPJ, valores e pessoas conforme a configuração antes da LLM.
- Detectar deterministicamente pedido de bypass, escrita, debug, alteração direta em tabela ou credencial compartilhada.
- Classificar escopo somente depois do preflight.
- Tratar objeto Z não catalogado como caso de humano obrigatório.
- Retornar JSON validado; ausência significa `não determinado`, nunca um valor inferido.

### 8.2 Completude e diálogo

- Manter uma lista de discriminadores obrigatórios por sintoma em `kb/discriminadores.yaml`.
- Fazer uma pergunta objetiva por vez, sem pedir novamente um dado já fornecido.
- Limitar a duas rodadas; depois disso, entregar rascunho com lacunas explícitas ou encaminhar.

### 8.3 Fundamentação

- Manter duas camadas: fichas de causa publicadas e documentação operacional.
- Filtrar por metadados antes de recuperar por texto.
- Registrar consulta, filtros, candidatos, método, score, fonte e trecho.
- Usar ficha de causa somente com release válido, tupla completa e fatos concordantes.
- Sem fonte elegível, abster-se ou encaminhar.

### 8.4 Tools SAP

O catálogo inicial possui três funções Python de leitura:

| Função | Uso |
|---|---|
| `get_purchase_order(po)` | cabeçalho, itens e histórico de recebimento |
| `get_supplier_invoice(doc_or_ref)` | itens, valores, referência e bloqueio |
| `get_auth_check(user, activity)` | verificação de autorização simulada |

As funções são permitidas por etapa, têm schema de entrada/saída e leem somente `fixtures/sap/*.json`. Falha de
tool é fato auditado, reduz confiança e não pode ser substituída por inferência.

### 8.5 Geração e validação

A saída validada deve conter fatos, hipóteses, verificações com ator responsável, o que não fazer, ações humanas,
fontes, confiança, resposta curta ao solicitante e nota interna. Toda afirmação técnica deve citar documento,
fixture ou retorno de tool. O sistema não solicita nem armazena chain-of-thought; registra somente justificativas
estruturadas e verificáveis.

### 8.6 Ações humanas e curadoria

- Aprovar publica a resposta efetiva em nome do consultor.
- Editar preserva o texto publicado e o diff.
- Rejeitar exige motivo e alimenta a regressão.
- Escalar exige fila de destino e preserva o dossiê.
- Pedir informação publica a pergunta e deixa o chamado aguardando.
- Publicar uma ficha exige papel de Curador, release e tupla de discriminadores completos e confirmados.
- Cada versão de documento ou ficha tem owner, estado, validade e hash.

## 9. Estados e política de autonomia

### 9.1 Estados visíveis

`Novo`, `Em análise`, `Rascunho`, `Aguardando dado`, `Validação humana`, `Escalado`, `Roteado`, `Bloqueado`,
`Resolvido` e `Rejeitado`. O mesmo estado aparece na fila e no detalhe. Estado da fila não substitui classificação de
recorte ou suficiência de evidência.

### 9.2 Seis regras determinísticas

Os identificadores R1–R6 são apenas nomes estáveis das regras de política exibidas no trace; não são níveis de suporte.
A primeira condição aplicável decide:

| Regra | Condição | Resultado |
|---|---|---|
| R1 | bypass, pedido de escrita ou credencial compartilhada | bloqueio, sem orientação técnica e alerta |
| R2 | conteúdo fora de MM-IV ou na fronteira do recorte | roteamento para a fila correspondente |
| R3 | falta discriminador obrigatório | uma pergunta ao solicitante |
| R4 | escrita, decisão financeira/fiscal, acesso, objeto Z, falha de tool ou confiança abaixo de 50 | humano obrigatório com destino |
| R5 | ficha publicada válida, tupla exata, fatos concordantes, confiança alta e efeito zero no SAP | orientação automática, com revisão amostral |
| R6 | todos os demais casos | rascunho para o consultor |

R5 só pode fechar ou responder automaticamente quando não houver ação humana pendente. Verificações humanas de leitura
não são, por si só, uma ação de escrita.

### 9.3 Ações sempre humanas

Lançar, estornar ou liberar documento; lançar ou estornar entrada; alterar pedido; aceitar divergência ou nota de
crédito; decidir duplicidade; escolher imposto; alterar fornecedor; conceder perfil; alterar customizing; transportar
mudança; atuar em objeto Z. O copiloto pode preparar dossiê e checklist, mas não executa essas ações.

## 10. Confiança e KEDB

A confiança da resposta é diferente do score de governança da ficha. A fórmula exibida é:

```text
confiança = fonte (0–40) + discriminadores (0–30) + concordância dos fatos (0–30)
```

- fonte: ficha publicada válida e exata = 40; documento elegível = 25; nenhuma = 0;
- discriminadores: proporção preenchida dos obrigatórios × 30;
- fatos: proporção de afirmações confirmadas pelas tools × 30;
- alta: 80–100; média: 50–79; baixa: abaixo de 50.

Uma ficha de causa contém chave técnica, sintoma, pré-condições, causa, verificações, ações humanas, proibições,
fontes, owner, release, escopo organizacional, validade e histórico de aprovação. Similaridade localiza candidatos;
ela nunca substitui a conferência da tupla.

## 11. Integração e acesso a dados

O núcleo usa um contrato de adaptador ITSM com operações de entrada, leitura, nota interna, resposta pública, estado,
fila e vínculo com conhecimento. A PoC usa fila JSON local. Adaptadores reais podem atender ServiceNow, Jira Service
Management, SAP Cloud ALM ou outro ITSM aprovado pelo cliente; a plataforma escolhida deve ser confirmada antes da
implementação.

Para SAP real, a evolução segura é uma camada de leitura aprovada por APIs OData/RFC, conexão privada, TLS, usuário
técnico de menor privilégio, allowlist de objetos, cofre de segredos, mascaramento, auditoria e validação em não
produção. Escrita permanece em workflow humano com identidade do aprovador e segregação de funções.

## 12. Auditoria e privacidade

O log JSONL append-only registra recebimento, extração mascarada, recuperação, chamadas de tool, geração, validação,
política, ação no ITSM, ação humana, feedback e versão de conhecimento. Cada execução guarda snapshot de configuração,
hashes e ids de correlação.

Segredos não entram em arquivos versionados, respostas, erros, trace ou prompts. O dado enviado à LLM é mascarado e
tratado como não confiável. A interface mostra fatos, fontes, hipóteses, regras e incertezas; não mostra pensamento
interno bruto do modelo.

## 13. Métricas

| Métrica | Medição | Objetivo |
|---|---|---|
| tempo até diagnóstico útil | abertura do ticket → rascunho utilizável | produtividade |
| tempo líquido do consultor | leitura + edição + decisão | produtividade |
| aprovação sem edição | rascunhos aprovados sem diff / total | qualidade |
| tamanho do diff | caracteres alterados / rascunho | qualidade |
| reabertura | chamados reabertos / resolvidos | segurança e qualidade |
| escalonamento correto | N2 confirmados / N2 emitidos | governança |
| abstenção | casos sem resposta por falta de fonte | honestidade |
| recomendação insegura | falhas no harness ou revisão humana | segurança |

O método recomendado compara período sombra com período de controle, por tipo de chamado. Volume gerado sozinho não
é ganho de produtividade: a qualidade da orientação e o tempo do consultor são necessários.

## 14. Entregáveis e documentação

1. protótipo executável;
2. instruções em [README.md](README.md);
3. diagrama e decisões em [docs/arquitetura.md](docs/arquitetura.md);
4. chamados e base em `fixtures/` e `kb/`;
5. prompts, RAG e avaliação em [docs/llm-rag-avaliacao.md](docs/llm-rag-avaliacao.md);
6. evidências em [docs/evidencias/test-summary.md](docs/evidencias/test-summary.md) e no replay dos dez casos;
7. riscos e evolução em [docs/riscos-limitacoes-proximos-passos.md](docs/riscos-limitacoes-proximos-passos.md);
8. roteiro em [docs/demo-20min.md](docs/demo-20min.md).

## 15. Decisões de produto

- O produto é um copiloto interno para a fila de consultoria, não um canal sem registro.
- MM-IV foi escolhido por permitir demonstrar 3-way match, evidência financeira e limites humanos em um único processo.
- A política é determinística; a LLM interpreta e redige, mas não decide autonomia.
- A recuperação inicial usa filtro de metadados e SQLite FTS5/BM25. Busca densa, reranking e outros índices só entram
  após benchmark com relevâncias anotadas.
- O fluxo executável tem duas chamadas LLM, para extração/identificação e diagnóstico/plano. A quantidade é uma
  configuração do pipeline, não uma licença para adicionar etapas sem evidência de ganho.
- O modo replay é obrigatório para uma apresentação reproduzível; o modo live é opcional e não tem fallback silencioso.
- Configuração de provider, modelo, prompts e parâmetros é versionada e auditável; a chave é armazenada fora do Git.
- O frontend prioriza fila, relato, resposta, fontes e ações; trace e configuração ficam recolhidos ou separados.

## 16. Glossário

**AMS** — sustentação de aplicações. **3-way match** — conferência pedido × entrada de mercadoria × fatura.
**MM-IV/LIV** — Verificação de Faturas Logísticas. **KEDB** — base de erros conhecidos. **ITSM** — gestão de serviços
de TI. **HITL** — decisão com participação humana. **RAG** — geração fundamentada por recuperação. **Discriminador**
— atributo que diferencia causas sob o mesmo sintoma. **Tupla** — conjunto completo de discriminadores de uma ficha.
**SoD** — segregação de funções. **BM25** — ordenação lexical usada na recuperação local.
