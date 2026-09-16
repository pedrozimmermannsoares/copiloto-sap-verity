# Desafio técnico — Assistente para análise de chamados SAP

Este documento resume o enunciado usado como critério de escopo do protótipo. O texto original está em
[`docs/insumos/desafio-tecnico-verity.pdf`](insumos/desafio-tecnico-verity.pdf).

## Contexto e objetivo

Uma equipe atende dúvidas e incidentes de SAP. Muitos chamados são analisados manualmente: o consultor interpreta
a solicitação, identifica o processo e o módulo, consulta documentação, verifica causas e orienta o usuário. A
atividade é repetitiva, depende da experiência individual e pode produzir respostas inconsistentes ou demoradas.

O desafio pede uma proposta e um protótipo funcional de um Assistente Inteligente para Análise de Chamados SAP,
com foco em aumentar a produtividade sem reduzir segurança ou confiabilidade.

## Recorte exigido

O candidato pode escolher qualquer módulo, exceto HR, e deve apresentar entre cinco e dez chamados fictícios de um
único processo desse módulo. Exemplos do enunciado incluem pedido de compra bloqueado, nota fiscal com erro,
divergência entre pedido e recebimento, documento contábil não lançado, ordem de venda bloqueada, falha de
integração e erro de configuração ou autorização.

Ao receber um chamado, a solução deve:

1. interpretar a solicitação;
2. identificar o processo SAP;
3. consultar uma base de conhecimento;
4. solicitar informação adicional quando necessário;
5. apresentar possíveis causas;
6. recomendar verificações ou próximos passos;
7. informar fontes e nível de confiança;
8. encaminhar para validação humana quando faltar informação ou houver risco.

Não é necessária integração com SAP real. Dados, documentos, APIs e respostas podem ser simulados.

## Requisitos mínimos

O protótipo deve demonstrar:

- uso de uma LLM;
- estratégia de prompt engineering;
- RAG ou outro mecanismo de fundamentação;
- tratamento de perguntas fora do escopo;
- prevenção de respostas inventadas ou sem evidência;
- Human-in-the-Loop em decisões críticas;
- registro de solicitação, resposta e fontes consultadas;
- pelo menos um cenário de sucesso e dois cenários de exceção;
- separação clara entre recomendações da IA e ações que dependem de autorização humana.

Agentes, ontologias, ferramentas externas e múltiplos modelos são opcionais; quando usados, precisam ter função e
justificativa ligadas ao problema.

## Entregáveis

1. código-fonte ou protótipo executável;
2. README com instruções de execução;
3. diagrama simples da solução;
4. base de conhecimento e chamados fictícios;
5. explicação das decisões;
6. evidências dos testes;
7. riscos, limitações e próximos passos;
8. demonstração de até 20 minutos.

O tempo sugerido é de duas horas. A sofisticação visual da interface não é um critério isolado.

## Rubrica

| Critério | Peso |
|---|---:|
| compreensão do processo e dos conceitos SAP | 20% |
| aplicação prática de IA generativa | 20% |
| qualidade do RAG, prompts e fundamentação | 20% |
| erros, riscos, segurança e alucinações | 15% |
| Human-in-the-Loop e limites de autonomia | 10% |
| organização, clareza e qualidade técnica | 10% |
| comunicação e demonstração | 5% |

## Perguntas obrigatórias da apresentação

- Qual atividade manual ou repetitiva está sendo transformada?
- Por que IA generativa é adequada?
- Como a solução evita respostas incorretas?
- Quando o assistente solicita mais informação?
- Quando a decisão é obrigatoriamente humana?
- Como acessar dados reais do SAP com segurança?
- Como medir redução de tempo, qualidade e ganho de produtividade?
