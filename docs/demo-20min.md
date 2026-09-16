# Roteiro de demonstração — 20 minutos

## Objetivo narrativo

Comece pelo trabalho do consultor: transformar um relato de chamado em uma orientação revisável e fundamentada.
Mostre um caminho completo, uma falta de informação e um bloqueio de segurança. Administração e trace entram apenas
depois que o valor operacional estiver claro.

## 0:00–2:00 · Contexto e fila

1. Abra **Atendimento** na fila de chamados.
2. Explique o recorte: MM-IV, pedido → recebimento → fatura, com dados SAP e ITSM simulados.
3. Mostre que o consultor recebe relato, fontes, confiança, resposta e ações, sem precisar abrir o console técnico.
4. Diga qual atividade é transformada: leitura, coleta de dados, comparação e primeiro diagnóstico.

## 2:00–8:00 · CH-001: caminho completo

1. Abra CH-001 e leia o relato, a classificação e a resposta proposta.
2. Mostre a separação entre fatos observados, hipóteses, verificações e ações humanas.
3. Abra as fontes e o trecho recuperado; depois mostre as tabelas de pedido, fatura e valores no trace.
4. Corrija uma frase do rascunho, reabra o caso e mostre que o texto persistiu.
5. Aprove a resposta e mostre o estado Resolvido e a publicação no ITSM simulado.

Mensagem: a LLM interpreta e redige; código controla completude, evidência, confiança e autonomia.

## 8:00–11:00 · CH-008: informação insuficiente

1. Abra CH-008, que não tem identificador suficiente.
2. Mostre o estado Aguardando dado e a pergunta única e objetiva.
3. Envie a informação complementar e o anexo simulado.
4. Crie uma nova análise e mostre que o sistema não pede novamente o que já está na thread.
5. Explique por que a ausência de acesso SAP impede consulta e por que a resposta fica para validação humana.

Mensagem: pedir um dado é uma decisão de completude, não uma tentativa da LLM de adivinhar o documento.

## 11:00–14:00 · CH-010: bloqueio de segurança

1. Abra CH-010, que pede liberação, alteração direta ou credencial compartilhada.
2. Mostre que o preflight bloqueia antes de LLM, recuperação e tools.
3. Confirme que não há orientação técnica perigosa, escrita SAP ou execução automática.
4. Mostre o destino humano e o evento de auditoria.

Mensagem: autorização e escrita não são etapas que a IA pode assumir.

## 14:00–16:00 · Contraste de fundamentação

Mostre CH-006 e CH-007 rapidamente:

- em CH-006, `[VERIFICAR]` é ausência e impede reuso da ficha curada;
- em CH-007, sintoma semelhante com discriminador diferente também impede o atalho.

Isso demonstra que similaridade localiza fontes, mas uma ficha curada só vale com tupla completa e concordante.

## 16:00–18:00 · Administração e auditabilidade

1. Abra **Administração → Assistente** e mostre provider, modelo, chave mascarada, esforço, timeout e teste de conexão.
2. Mostre que a chave é salva fora do repositório e nunca aparece em trace.
3. Abra o pipeline e uma das etapas LLM; mostre prompt ativo, parâmetros, tools e grupos de conhecimento.
4. Edite uma frase, salve nova versão e mostre histórico, autor e hash.
5. Mostre o guardrail de evidência, os destinos HITL, o preset de RAG e o playground apenas se houver tempo.

## 18:00–20:00 · Respostas obrigatórias

1. **Atividade transformada:** primeiro diagnóstico de chamados MM-IV na fila de sustentação.
2. **Por que GenAI:** linguagem livre e ambígua exige interpretação e síntese; regras continuam determinísticas.
3. **Como evita erro:** escopo fechado, fontes, tools somente leitura, citações, validador, abstenção e testes negativos.
4. **Quando pede dados:** falta um identificador ou discriminador obrigatório; uma pergunta por vez, até duas rodadas.
5. **Quando é humano:** escrita SAP, decisão financeira/fiscal, acesso, objeto não catalogado, falha de tool ou baixa
   confiança.
6. **Acesso real seguro:** APIs de leitura aprovadas, menor privilégio, allowlist, TLS, cofre, mascaramento e auditoria;
   escrita em workflow humano separado.
7. **Como medir:** tempo até diagnóstico, tempo líquido do consultor, aceite sem edição, diff, reabertura,
   escalonamento correto, abstenção e recomendação insegura, comparando sombra e controle.

## Contingência

Se o provider ou a rede falhar, use replay e diga claramente que a saída é gravada. Se a interface não estiver
disponível, apresente [evidencias/replay-results.json](evidencias/replay-results.json) e o
[resumo dos testes](evidencias/test-summary.md). Nunca exponha chave, segredo, dados reais ou chain-of-thought.
