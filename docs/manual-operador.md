# Manual do operador — Copiloto SAP MM-IV

## Iniciar

Na raiz do projeto, execute `docker compose up --build` e abra `http://127.0.0.1:8000`. A interface começa em
**Atendimento**, onde o consultor encontra a fila e o detalhe do chamado. O modo local e os comandos de teste estão
no [README](../README.md).

## Papéis

### Consultor

O consultor lê o relato, a classificação, as fontes, a confiança e a resposta proposta. Pode aprovar, editar o
rascunho, rejeitar, escalar ou pedir informação. A aprovação publica o texto efetivo em nome do consultor; a edição
preserva o diff. O consultor não executa escrita SAP pelo copiloto e não publica conhecimento.

### Curador

O Curador cria e edita documentos e fichas em Rascunho, Em revisão ou Publicado. Uma ficha de causa exige release e
tupla de discriminadores completa e confirmada. Cada gravação gera versão e hash; publicar exige o papel de Curador.

### Administrador

Na Administração, configura provider, modelo, chave, esforço e timeout da LLM; consulta e edita etapas do pipeline,
tools permitidas, grupos de conhecimento, integrações e preset de RAG. Prompts ligados às etapas LLM são versionados
com autor, motivo e hash. A chave é armazenada em `data/settings/llm.json`, fora do Git, e aparece apenas mascarada.

### Aprovador humano

Executa fora do copiloto qualquer liberação, lançamento, estorno, alteração de pedido, alteração de mestre,
concessão de acesso, mudança de customizing ou decisão financeira/fiscal.

## Atendimento de um chamado

1. Abra um chamado na fila.
2. Leia o relato, as mensagens, anexos e campos da origem.
3. Confira Estado, Recorte, suficiência de evidência, sistema e cliente.
4. Leia fatos, hipóteses, verificações, fontes e confiança.
5. Tome uma ação: aprovar, corrigir, pedir informação, rejeitar ou escalar.
6. Abra **Ver análise e trace** quando precisar conferir recuperação, tools, regras ou auditoria.

Abrir um caso não muda seu estado. O histórico de runs fica dentro do chamado. Execuções anteriores são preservadas;
uma reanálise cria outro run e registra as premissas adicionadas.

## Estados

Os mesmos rótulos aparecem na fila e no detalhe: **Novo**, **Em análise**, **Rascunho**, **Aguardando dado**,
**Validação humana**, **Escalado**, **Roteado**, **Bloqueado**, **Resolvido** e **Rejeitado**.

`Estado` descreve o trabalho da fila. `Recorte` descreve se o conteúdo pertence a MM-IV, está fora da fronteira ou
precisa de informação. Não confunda estado com nível de suporte ou modo de automação.

## Cliente e acesso SAP

Integração de chamados e acesso SAP são contratos diferentes. O contexto do caso informa o cliente, sistema e estado:

- **Sem acesso:** nenhuma tool SAP é chamada;
- **Acesso somente leitura pendente:** tools bloqueadas até destino e credencial serem aprovados;
- **Fixture da demonstração:** somente dados sintéticos locais;
- **Conectado somente leitura:** estado previsto para uma integração real aprovada, não usado nesta PoC.

Uma referência de credencial aponta para um cofre futuro; a credencial não entra no repositório. Sem acesso, use relato
e anexos, registre a lacuna e aguarde evidência ou encaminhamento.

## Fatos, fontes e tools

No trace, a etapa de recuperação mostra consulta, filtros, método, título, trecho, score e documentos usados. Clique
em uma fonte para abrir o documento completo na Curadoria. A etapa de leitura mostra pedido, fatura, recebimento,
preço, quantidade, moeda ou autorização conforme a tool usada. O retorno JSON fica recolhido.

As tools são somente leitura e usam fixtures sintéticas. Se uma consulta falhar, a falha aparece no trace e a confiança
é reduzida; o sistema não preenche o valor por inferência.

## Corrigir ou encaminhar

- **Corrigir rascunho:** edita o texto que será publicado.
- **Corrigir premissas e reanalisar:** adiciona pedido, fatura, sintoma ou nota do consultor e cria novo run.
- **Pedir informação:** publica uma pergunta objetiva e deixa o chamado em Aguardando dado.
- **Rejeitar:** exige motivo e registra a decisão.
- **Escalar:** exige fila de destino e preserva o dossiê.
- **Marcar fonte/tool como irrelevante:** registra feedback e exclui o alvo da próxima reanálise; o histórico anterior
  permanece intacto.

## Administração da LLM e do pipeline

1. Abra **Administração → LLM**.
2. Selecione provider, modelo, esforço e timeout; informe a chave no campo de senha.
3. Salve e use **Testar conexão** para obter resultado sem revelar segredo.
4. Abra **Pipeline**, selecione a versão publicada e uma etapa.
5. Revise parâmetros, tools e grupos de conhecimento autorizados.
6. Em uma etapa LLM, abra o prompt ativo, edite e salve uma nova versão com motivo.

A interface chama `GET /v1/config/llm` e `PUT /v1/config/llm`. A chave permanece fora do Git em
`data/settings/llm.json`, com permissão 0600. Variáveis de ambiente são alternativa para automação; a precedência é
settings → ambiente → padrão.

## Curadoria

1. Em **Curadoria**, clique **Novo**.
2. Informe id, título, owner, grupo, processo, transações, release e conteúdo fornecido.
3. Salve em Rascunho, Em revisão ou Publicado.
4. Confira versão e hash.
5. Busque uma expressão para confirmar a indexação.

Uma ficha Publicada precisa de discriminadores completos e confirmados. O texto `[VERIFICAR]` não conta como valor
preenchido. A similaridade pode encontrar um candidato, mas não autoriza reuso automático.

## Limites conhecidos

SAP e ITSM são simulados; o anexo demonstrado preserva os metadados e texto disponível, sem representar OCR completo.
Não há SSO/RBAC, escrita SAP, embeddings habilitados ou workflow de mudança real. Release, mensagem, chave de
tolerância e objeto de autorização não confirmados aparecem como `[VERIFICAR]` ou não são citados.
