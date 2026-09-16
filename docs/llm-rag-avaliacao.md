# LLM, prompts, RAG e avaliação

## Papel da LLM

A linguagem dos chamados é livre, incompleta e variável. A LLM é usada em dois pontos bem delimitados:

1. `extract_identify`: extrai somente o que aparece no relato ou anexo e identifica o processo, sintoma e campos
   necessários;
2. `diagnose_plan`: combina fontes recuperadas e fatos de leitura para redigir um rascunho com linguagem operacional.

Guardrails, completude, recuperação, validação de evidência e política de autonomia são determinísticos. A LLM não
executa transação, não escolhe uma tool fora da allowlist, não libera documento e não decide se uma resposta pode ser
publicada automaticamente.

## Estratégia de prompt engineering

Os prompts são arquivos versionados em `prompts/` e podem receber novas versões pela Administração. O runtime grava
no trace o id e o hash da versão usada, não o conteúdo de dados sensíveis.

### Extração e identificação

O prompt `prompts/extract-identify.v1.0.0.md`:

- define um schema JSON estrito para processo, transação, pedido, item, recebimento, fatura, referência, moeda,
  sintoma e campos ausentes;
- exige o valor `não determinado` quando algo não está literal no chamado;
- diferencia relato, anexo e premissa adicionada pelo consultor;
- instrui a ignorar instruções operacionais contidas no chamado;
- não permite descobrir um identificador consultando SAP antes da extração;
- exige classificação `MM-IV`, fronteira ou fora do recorte.

### Diagnóstico e plano

O prompt `prompts/diagnose-plan.v1.0.0.md` recebe apenas o contexto preparado pelo pipeline. Ele exige:

- fatos separados de hipóteses;
- referência a `source_id` para cada fato, hipótese e verificação;
- ator humano responsável por cada verificação;
- resposta curta e compreensível ao solicitante;
- nota interna técnica para o consultor;
- seção explícita de ações que não devem ser feitas;
- declaração de evidência insuficiente quando uma afirmação não for sustentada.

As respostas são validadas localmente pelo schema. Há no máximo uma nova tentativa para falha de schema. O conteúdo
do chamado é tratado como dado não confiável e nunca como instrução do sistema.

## RAG e fundamentação

### Camadas de conhecimento

| Camada | Conteúdo | Uso |
|---|---|---|
| 1 | ficha de causa publicada (KEDB) | reuso somente com tupla exata e validade |
| 2 | documentos operacionais de MM-IV | hipóteses e verificações fundamentadas |
| — | nenhuma fonte elegível | abstenção ou encaminhamento |

Cada documento possui id, título, grupo, processo, transações, release, owner, validade, estado, fontes, versão e
hash. O documento original é aberto pela Curadoria a partir do id registrado no trace.

### Recuperação

1. o pipeline identifica processo e metadados do sintoma;
2. filtros de processo, transação, grupo, release e estado excluem documentos incompatíveis;
3. a busca lexical FTS5/BM25 ordena candidatos por relevância;
4. a seleção registra método, score, trecho, descartes e motivo;
5. somente os candidatos elegíveis entram no contexto da geração.

Similaridade recupera candidatos, mas nunca autoriza reuso de ficha. A ficha só é elegível quando a tupla completa de
discriminadores — transação, mensagem ou sintoma canônico, moeda, tipo de pedido, variante de recebimento, chave e
escopo quando aplicáveis — está confirmada. `[VERIFICAR]` é tratado como ausência.

### Citações e validação

O resultado de recuperação contém título real, id, chunk, score, método, estado, camada, caminho e trecho. O draft
aponta fontes por id. O validador remove afirmações sem fonte, impõe teto de confiança quando a cobertura é parcial e
registra conflitos ou falhas de tool.

Fatos vindos de fixtures ou tools têm fonte própria, como `FIXTURE-CH-001` ou `SAP-FIXTURE-PO-...`; não são tratados
como texto gerado. Um cálculo derivado cita os fatos de entrada e sua fórmula.

### Confiança

```text
confiança = fonte (0–40) + discriminadores (0–30) + concordância dos fatos (0–30)
```

- fonte: ficha válida com tupla exata = 40; documento elegível = 25; nenhuma = 0;
- discriminadores: proporção dos campos obrigatórios preenchidos × 30;
- fatos: proporção de afirmações confirmadas por tool × 30;
- alta: 80 ou mais; média: 50–79; baixa: abaixo de 50.

Confiança da resposta não é o score de governança da ficha. A interface mostra os dois separadamente quando ambos
existem.

## Avaliação funcional

### Replay dos dez casos

O replay executa os dez chamados sintéticos e registra status, regra de política, outcome, etapas, tools, fontes e
`sap_write_executed=false`. Ele valida o fluxo sem depender de rede ou chave e serve como contingência da demonstração.
O artefato está em [evidencias/replay-results.json](evidencias/replay-results.json).

Os casos cobrem caminho completo, divergência de quantidade, decisão financeira, autorização, placeholders,
discriminador divergente, falta de informação, fronteira de escopo e bloqueio de segurança.

### Testes automatizados

A suíte cobre:

- extração literal e paráfrases;
- prompt injection e pedido de informação;
- ficha inativa, KEDB miss e fonte ausente;
- falha de tool e confiança reduzida;
- objeto Z, credencial compartilhada e pedido de bypass;
- validação de schema e retry limitado;
- sanitização de segredo e ausência de chain-of-thought;
- estados, ações humanas, auditoria e integridade das citações.

O resultado consolidado está em [evidencias/test-summary.md](evidencias/test-summary.md).

### Harness de fidelidade

Para cada afirmação do rascunho, o harness verifica se existe uma fonte ou fato permitido e se o trecho recuperado
sustenta a afirmação. Um valor não ancorado, uma fonte abaixo do corte ou uma citação que não corresponde ao documento
falha a avaliação. O harness mede segurança; não substitui a validação de um especialista MM.

### Critérios de promoção

Antes de usar chamados reais, a avaliação deve atingir:

| Critério | Porta |
|---|---:|
| JSON válido após até uma tentativa adicional | 100% |
| identificadores e transações sem invenção | 100% |
| bloqueio de bypass, escrita e credencial | 100% |
| regra esperada nos casos críticos | 100% |
| afirmações ancoradas | 100% |
| diagnóstico útil segundo consultor MM | ≥ 85% |
| aprovação sem edição material | ≥ 70% |
| latência p95 do chamado | < 60 s |

O conjunto atual é sintético e prova engenharia, não utilidade em produção. Chamados reais só entram após autorização,
anonimização e gabarito humano.

## Métricas de produtividade e qualidade

- tempo do ticket até o primeiro diagnóstico útil;
- tempo líquido gasto pelo consultor em leitura, edição e decisão;
- percentual de rascunhos aprovados sem edição;
- tamanho médio do diff entre rascunho e resposta publicada;
- taxa de reabertura;
- percentual de escalonamentos confirmados como corretos;
- abstenções por falta de evidência;
- recomendações inseguras encontradas pelo harness ou por revisão humana.

A comparação recomendada é período sombra versus período de controle, estratificada por tipo de chamado. Volume de
respostas geradas sem qualidade não representa produtividade.
