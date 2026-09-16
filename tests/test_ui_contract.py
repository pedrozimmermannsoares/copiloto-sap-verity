import re
import unittest
from pathlib import Path


HTML_PATH = Path(__file__).resolve().parents[1] / "docs" / "mockup" / "copiloto-sap.html"
HTML = HTML_PATH.read_text(encoding="utf-8")


class UIContractTests(unittest.TestCase):
    def test_channel_names_use_real_product_labels(self) -> None:
        self.assertNotIn("ServeSignal", HTML)
        self.assertNotIn("servesignal", HTML)
        self.assertIn("servicenow:'ServiceNow'", HTML)

    def test_header_navigation_has_three_areas_and_no_area_switcher(self) -> None:
        header = re.search(r'<header class="top">([\s\S]*?)</header>', HTML)
        self.assertIsNotNone(header)
        self.assertIn('class="area-tabs"', header.group(1))
        for area in ("Atendimento", "Documentos", "Configuração"):
            self.assertIn(area, header.group(1))
        self.assertNotIn("Trocar área", HTML)
        self.assertNotIn("data-role-switch", HTML)
        self.assertIn("nav-toggle", HTML)
        self.assertIn("@media(max-width:930px)", HTML)
        self.assertNotIn("branch", HTML.lower())
        self.assertNotIn("runtime\"", header.group(1).lower())

    def test_filter_contract_uses_product_state_sets_and_does_not_mutate_on_open(self) -> None:
        self.assertIn("const CLOSED_STATES=new Set(['resolved','rejected','routed','blocked','escalated'])", HTML)
        self.assertIn("const MINE_STATES=new Set(['new','analysis_pending','draft','waiting_data','human_validation'])", HTML)
        self.assertIn("state==='human_validation'||!target", HTML)
        self.assertIn("if(app.queueView==='closed')return CLOSED_STATES.has(state)", HTML)
        self.assertIn("if(app.queueView==='mine')", HTML)
        self.assertNotIn("update_ticket_state", HTML)
        self.assertNotIn("work_state", HTML.split("function renderQueue", 1)[1].split("function smap", 1)[0])

    def test_single_state_badge_is_reused_in_queue_case_and_state_block(self) -> None:
        self.assertIn("function badge(state", HTML)
        self.assertIn('data-state="${canonical}"', HTML)
        self.assertIn("badge(state,STATE_META[state].label", HTML)
        self.assertGreaterEqual(HTML.count("badge(state,STATE_META[state].label"), 2)
        for state in (
            "new",
            "analysis_pending",
            "draft",
            "waiting_data",
            "human_validation",
            "escalated",
            "routed",
            "blocked",
            "resolved",
            "rejected",
        ):
            self.assertIn(f"data-state={state}", HTML)
        self.assertIn("badge-outline", HTML)
        self.assertIn("classificationBadge", HTML)

    def test_case_keeps_the_demo_story_short_and_progressively_disclosed(self) -> None:
        for section in (
            "Chamado",
            "Resposta ao solicitante",
            "Ações",
            "Como chegou a esta resposta",
        ):
            self.assertIn(section, HTML)
        case_render = HTML[HTML.index("function renderCase"):HTML.index("function renderTrace")]
        positions = [case_render.index(section) for section in ("Chamado", "Resposta ao solicitante", "Ações")]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("Ver histórico do chamado", case_render)
        self.assertNotIn("<h2 class=\"section-title\">Identidade</h2>", case_render)
        self.assertNotIn("<h2 class=\"section-title\">Estado</h2>", case_render)
        self.assertNotIn("<h2 class=\"section-title\">Recorte</h2>", case_render)
        for token in ("messageThread", "normalizedMessages", "attachments_ids", "message_id", "mime_type", "extracted_text", "preview", "visibility", "openAttachment", "Dados informados para a reanálise"):
            self.assertIn(token, HTML)
        self.assertIn("/tickets/${encodeURIComponent(app.selected)}/messages", HTML)
        self.assertIn("Confiança:", HTML)
        self.assertIn("Somente orientação · não altera o SAP", HTML)
        self.assertNotIn("response.confidence.total", case_render)

    def test_trace_is_collapsed_with_a_short_summary_and_source_drawer(self) -> None:
        self.assertIn('aria-label="Como chegou a esta resposta"', HTML)
        self.assertIn('<details class="analysis"', HTML)
        self.assertIn("trace-summary", HTML)
        for label in ("Fontes usadas", "Decisão"):
            self.assertIn(f"<b>{label}</b>", HTML)
        for group in ("Ficha de causa exata", "Candidatos da busca textual (BM25)", "Usados na resposta"):
            self.assertIn(group, HTML)
        for field in ("result_json?.retrieval", "kedb_exact", "fts5_bm25", "exact_kedb_match", "results_json", "score", "document_id", "sources_used", "sources_index", "input_summary_json", "output_summary_json"):
            self.assertIn(field, HTML)
        self.assertIn("Método:", HTML)
        self.assertIn("data-rag-doc", HTML)
        self.assertIn("function openRagDocument", HTML)
        self.assertIn("/knowledge/documents/${encodeURIComponent(id)}", HTML)
        self.assertIn("const documents=await api(`${API}/knowledge/documents`)", HTML)
        self.assertIn("function sourceChip", HTML)
        self.assertNotIn("Hipóteses da IA", HTML)

    def test_running_analysis_remains_visible_and_history_does_not_stop_polling(self) -> None:
        self.assertIn("function processingMarkup()", HTML)
        self.assertIn("Análise em andamento", HTML)
        self.assertIn("data-open-run=", HTML)
        self.assertIn("app.activeRunId=run.id", HTML)
        self.assertIn("app.traceOpen=true", HTML)
        self.assertIn("app.activeRunId!==id", HTML)
        self.assertIn("document.activeElement?.matches?.('[data-history]')", HTML)
        select_run = HTML[HTML.index("async function selectRun"):HTML.index("function liveConfigured")]
        self.assertNotIn("clearTimeout(app.poll)", select_run)
        self.assertIn("`${API}/runs/${id}`", select_run)
        trace = HTML[HTML.index("function uiRenderTrace"):HTML.index("function uiWorkflowPublished")]
        self.assertIn("app.traceOpen?'open':''", trace)
        self.assertIn("runActive(run)?'Em execução'", trace)

    def test_admin_sections_are_ordered_and_editable_with_safe_fallbacks(self) -> None:
        admin = HTML[HTML.index("function uiRenderAdmin"):HTML.index("function uiBindAdmin")]
        sections = [
            admin.index(f"render{function_name}()")
            for function_name in (
                "Assistant",
                "Pipeline",
                "Guardrails",
                "Hitl",
                "Integrations",
                "Recovery",
            )
        ]
        self.assertEqual(sections, sorted(sections))
        for title in (
            "Conexão com o modelo",
            "Pipeline",
            "Proteções de entrada",
            "Decisão humana",
            "Integrações",
            "Recuperação (RAG)",
        ):
            self.assertIn(f"<h2>{title}</h2>", HTML)
        for hidden in ("renderAdvanced()", "renderPlayground()", "renderTools()"):
            self.assertNotIn(hidden, admin)
        for endpoint in (
            "/config/llm",
            "/config/llm/test",
            "/config/workflows/",
            "/stages/",
            "/config/integrations/",
            "/config/sap-systems/",
        ):
            self.assertIn(endpoint, HTML)
        for field in ("provider", "model", "base_url", "api_key_masked", "api_key_set", "reasoning_effort", "timeout_seconds", "runtime", "sandbox", "data_source", "module", "function", "knowledge_groups", "allowed_tools", "prompt_content", "secret_set", "secret_masked", "runtime_note"):
            self.assertIn(field, HTML)
        self.assertIn("type=\"password\"", HTML)
        self.assertIn("Edição indisponível nesta instância", HTML)
        self.assertIn("Python", HTML)
        self.assertIn("Em processo", HTML)
        self.assertIn("sem sandbox", HTML)
        self.assertIn("somente leitura", HTML)

    def test_admin_pins_the_published_mmiv_assistant_pipeline(self) -> None:
        self.assertIn("const UI_DEMO_PIPELINE='PIPE-MMIV@4.0'", HTML)
        self.assertIn("function uiWorkflowPublished(workflow)", HTML)
        self.assertIn("metadata.scope||workflow.scope)==='MM-IV'", HTML)
        self.assertIn("(metadata.status||workflow.status)==='published'", HTML)
        self.assertIn("workflowList.find(uiWorkflowPublished)", HTML)
        self.assertIn("app.workflows=selectedWorkflow?[selectedWorkflow]:[]", HTML)
        self.assertIn("function uiWorkflowVersion(){return UI_DEMO_PIPELINE}", HTML)
        self.assertIn("<strong>Assistente SAP MM-IV</strong>", HTML)
        pipeline = HTML[HTML.index("function uiRenderPipeline"):HTML.index("function renderAssistant")]
        self.assertNotIn("DEALER-SAP@1.0", pipeline)

    def test_ticket_badges_keep_policy_rules_only_in_trace(self) -> None:
        case_render = HTML[HTML.index("function renderCase"):HTML.index("function retrievalEvents")]
        self.assertIn("badge(state,STATE_META[state].label", case_render)
        for rule, label in (
            ("R1", "bloqueio de segurança"),
            ("R2", "roteamento"),
            ("R3", "aguardando informação"),
            ("R4", "validação humana"),
            ("R5", "orientação automática"),
            ("R6", "rascunho fundamentado"),
        ):
            self.assertIn(f"{rule}:'{label}'", HTML)
        self.assertIn("function uiPolicyRule(rule)", HTML)
        self.assertNotIn("R6", case_render)
        self.assertNotIn("decision.rule", case_render)

    def test_trace_summaries_are_readable_without_raw_json(self) -> None:
        trace = HTML[HTML.index("function uiRenderTrace"):HTML.index("function uiWorkflowPublished")]
        self.assertIn("function uiSummaryTable(value,label)", HTML)
        self.assertIn("function stageSummary(stage){return uiStageSummary(stage)}", HTML)
        self.assertIn("input_summary_json", HTML)
        self.assertIn("output_summary_json", HTML)
        self.assertIn("<table class=\"kv\">", HTML)
        self.assertNotIn("data-raw-run", trace)
        self.assertNotIn("Ver retorno bruto", HTML)
        self.assertIn('<summary class="analysis-summary">', trace)
        self.assertNotIn("function collapseTrace()", HTML)

    def test_stage_kinds_channels_and_step_tokens_are_human_and_separate(self) -> None:
        for key, label in (
            ("code", "Regra de negócio"),
            ("llm", "Modelo de linguagem"),
            ("retrieval", "Recuperação de conhecimento"),
            ("tool_group", "Ferramentas de leitura"),
            ("integration", "Integração com o registro de chamados"),
            ("human_gate", "Validação humana"),
        ):
            self.assertIn(f"{key}:'{label}'", HTML)
        self.assertNotIn("HUMAN GATE", HTML)
        self.assertIn("function uiStageStatusBadge(status)", HTML)
        self.assertIn("data-stage-status=", HTML)
        self.assertIn("canonical", HTML)
        self.assertIn("const UI_CHANNEL_LABEL", HTML)
        self.assertIn("Jira Service Management", HTML)
        self.assertIn("aria-label=", HTML)
        for token in ("<i>SN</i>", "<i>JS</i>", "<i>SS</i>", "<i>@</i>"):
            self.assertNotIn(token, HTML)

    def test_identity_native_fields_use_human_labels(self) -> None:
        self.assertIn("item:'Item'", HTML)
        self.assertIn("'configuration item':'Item de configuração'", HTML)
        self.assertIn("configuration_item:'Item de configuração'", HTML)
        self.assertIn("function uiFieldLabel(value)", HTML)
        self.assertIn("function nativeFields(record,ticket){return uiNativeFields(record,ticket)}", HTML)
        self.assertIn("safe(uiFieldLabel(key))", HTML)
        self.assertNotIn("FIELD_PT[key]||display(key)", HTML)

    def test_admin_guardrail_hitl_and_live_model_contracts(self) -> None:
        self.assertIn("/config/guardrails", HTML)
        self.assertIn("app.guardrails=guardrails||{}", HTML)
        self.assertIn("function renderGuardrails()", HTML)
        self.assertIn("Política protegida", HTML)
        self.assertIn("Alteração controlada", HTML)
        self.assertIn("Aplicação", HTML)
        self.assertIn("Ação", HTML)
        self.assertIn("Cobertura mínima das afirmações", HTML)
        self.assertIn("minimum_claim_coverage", HTML)
        self.assertIn("function renderHitl()", HTML)
        self.assertIn("uiGuardrailConfig().supervisors", HTML)
        self.assertIn("function renderAdvanced()", HTML)
        for tooltip in ("Tempo máximo para concluir", "Quantidade máxima de novas tentativas", "Limite de reentrada"):
            self.assertIn(tooltip, HTML)
        self.assertNotIn("function renderPlayground()", HTML)
        self.assertNotIn("function runPlayground(event)", HTML)
        self.assertNotIn("data-playground-result", HTML)
        self.assertNotIn("Gravado", HTML)
        self.assertNotIn("Demonstração gravada", HTML)
        self.assertIn("Modelo padrão", HTML)
        self.assertIn("Modelo desta etapa", HTML)
        self.assertIn("Similaridade mínima", HTML)
        self.assertIn("function applyAdminTooltips()", HTML)
        self.assertIn("Configuração avançada do assistente", HTML)
        self.assertIn("Credencial write-only; nunca é exibida", HTML)
        consultant = HTML[HTML.index('id="view-consultant"'):HTML.index('id="view-curator"')]
        self.assertNotIn("playground", consultant.lower())

    def test_pipeline_only_shows_controls_that_apply_to_each_stage(self) -> None:
        self.assertIn("function stageEditor(stage,readonly)", HTML)
        self.assertIn("if(kind==='LLM')return llmStageForm", HTML)
        self.assertIn("if(key==='completeness')return completenessStageForm", HTML)
        self.assertIn("if(key==='evidence')return evidenceStageForm", HTML)
        self.assertIn("if(kind==='TOOL_GROUP')return toolStageForm", HTML)
        self.assertIn("Identificador exigido", HTML)
        self.assertIn("Máximo de pedidos de informação", HTML)
        self.assertIn("Ferramentas permitidas nesta etapa", HTML)
        self.assertIn("Usar o modelo padrão", HTML)
        self.assertNotIn("<label>Modelo vinculado</label>", HTML)

    def test_operator_surfaces_do_not_emit_raw_stage_or_channel_enums(self) -> None:
        self.assertNotIn("HUMAN GATE", HTML)
        self.assertNotIn("extract_identify</", HTML)
        self.assertNotIn("data-state=\"new\">Pendente", HTML)
        self.assertNotIn("<i>SN", HTML)
        self.assertNotIn("<i>JS", HTML)
        self.assertNotIn("<i>SS", HTML)
        self.assertNotIn("<i>@", HTML)

    def test_human_edits_and_evidence_counter_are_rendered_without_retrieval_feedback_noise(self) -> None:
        self.assertIn("app.run?.effective_response||edited", HTML)
        self.assertNotIn("function sourceFeedbackControl(id)", HTML)
        self.assertNotIn("function openSourceFeedback(id)", HTML)
        self.assertNotIn("Marcar irrelevante", HTML)
        self.assertNotIn("data-feedback-source", HTML)
        self.assertIn("Number(evidence.removed_claims||0)", HTML)
        self.assertIn("Afirmações removidas:", HTML)
        self.assertIn("function evidenceMarkup(evidence)", HTML)
        self.assertNotIn("stageBodyBeforeEvidenceFix", HTML)

    def test_reanalysis_is_live_only_and_blocks_without_a_key(self) -> None:
        self.assertIn("function liveConfigured()", HTML)
        self.assertNotIn("function preferredExecutionMode()", HTML)
        self.assertNotIn('name="execution_mode"', HTML)
        self.assertIn("Ao vivo ·", HTML)
        self.assertIn("Conexão ao vivo não configurada", HTML)
        self.assertIn("Salve a chave do OpenRouter", HTML)
        self.assertIn("execution_mode:'live'", HTML)
        self.assertIn("startRun({purchase_order:", HTML)
        self.assertIn("app.health=await api(`${API}/health`)", HTML)
        select_ticket = HTML[HTML.index("async function selectTicket"):HTML.index("async function selectRun")]
        self.assertNotIn("app.mode", select_ticket)
        self.assertNotIn("app.run?.execution_mode", select_ticket)

    def test_dates_are_rendered_in_sao_paulo_with_an_explicit_offset(self) -> None:
        formatter = HTML[HTML.index("function fmt(value)"):HTML.index("function toast(message)")]
        self.assertIn("timeZone:'America/Sao_Paulo'", formatter)
        self.assertIn("timeZoneName:'shortOffset'", formatter)
        self.assertIn("`${text}Z`", formatter)
        self.assertIn("function llmErrorMessage(error)", HTML)
        self.assertIn("O OpenRouter está temporariamente sem capacidade", HTML)
        self.assertIn("O modelo respondeu em um formato inválido", HTML)

    def test_persona_is_contextual_outside_atendimento(self) -> None:
        activate = HTML[HTML.index("function activateArea"):HTML.index("async function boot")]
        self.assertIn("selected==='curator'?'<b>Ana Souza</b> · Documentos'", activate)
        self.assertIn("'<b>Ana Souza</b> · Configuração'", activate)
        self.assertIn("selected==='consultant'?'<b>Ana Souza</b> · Consultora MM N2'", activate)

    def test_curator_is_a_document_register_with_search_content_and_metadata(self) -> None:
        for token in ("id=\"ksearch\"", 'id="kbody"', "loadKnowledge", "viewDocument", "openDocumentDrawer", "saveDocument", "reindexKnowledge", "/knowledge/documents"):
            self.assertIn(token, HTML)
        for column in ("Título", "Tipo", "Transações", "Estado", "Versão", "Validade", "Responsável"):
            self.assertIn(column, HTML)
        self.assertIn("X-Operator-Role", HTML)
        self.assertIn("Salvo", HTML)

    def test_final_product_copy_is_human_in_curator_pipeline_and_attachments(self) -> None:
        self.assertIn("function uiDocumentType(documentData)", HTML)
        self.assertIn("type==='documentation')return'Documentação'", HTML)
        self.assertIn("function markdown(value)", HTML)
        self.assertIn("${markdown(documentData.body)}", HTML)
        self.assertIn("function uiDocumentMeta(documentData)", HTML)
        for transition in (
            "safe:'Seguro'",
            "blocked:'Bloqueado'",
            "incomplete:'Incompleto'",
            "out_of_scope:'Fora do recorte'",
            "facts_available:'Fatos disponíveis'",
            "tool_failure:'Falha de consulta'",
        ):
            self.assertIn(transition, HTML)
        self.assertIn("function renderParameterFields(parameters,readonly)", HTML)
        self.assertIn("Sem parâmetros", HTML)
        self.assertIn("data-parameter-key", HTML)
        self.assertNotIn('textarea name="parameters"', HTML)
        self.assertIn(" · Prévia", HTML)

    def test_old_didactic_copy_and_layered_implementations_are_gone(self) -> None:
        removed = (
            "Trocar área",
            "Ver análise e trace",
            "Hipóteses da IA",
            "Classificação do conteúdo, separada do estado da fila.",
            "Consulte, revise e publique documentos da base.",
            "Integrações, ferramentas, pipeline e prompts da operação.",
            "Uma ficha por documento; sem sobreposição",
            "Relevância: quanto maior o valor",
            "Replay: usa os casos determinísticos da demo",
            "Acesso intencional",
            "Superfície operacional canônica",
            "const baseStageBody",
            "const previousStageBody",
            "const finalStageBody",
            "renderCase=",
            "renderQueue=",
            "setupRoleSwitch",
        )
        for value in removed:
            self.assertNotIn(value, HTML)
        for name in ("renderQueue", "renderCase", "renderTrace", "stageBody", "renderAdmin", "loadKnowledge", "openRagDocument", "ensureDrawer", "activateArea"):
            self.assertEqual(len(re.findall(rf"(?:function|async function) {name}\b", HTML)), 1, name)


if __name__ == "__main__":
    unittest.main()
