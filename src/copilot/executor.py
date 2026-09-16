from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from .knowledge import KEDBMatcher, KnowledgeDocument, SQLiteKnowledgeStore
from .llm import LLMAdapter, LLMAdapterError
from .policy import PolicyInput, evaluate_policy, run_preflight, validate_evidence
from .repository import Repository
from .sap_tools import SapTools
from .trace import PriceCard, TokenUsage, estimate_llm_cost
from .workflow import WorkflowDefinition


PROJECT_ROOT = Path(__file__).resolve().parents[2]
STAGE_KEYS = (
    "preflight",
    "extract_identify",
    "completeness",
    "retrieve",
    "sap_read",
    "diagnose_plan",
    "evidence",
    "policy",
    "output",
)
UNKNOWN = {None, "", "não determinado", "nao determinado", "não informado"}
LUNA_PRICE = PriceCard(
    version="openai-2026-09-14",
    input_per_million=Decimal("0.20"),
    cached_input_per_million=Decimal("0.02"),
    output_per_million=Decimal("1.20"),
)
OPENROUTER_LUNA_PRICE = PriceCard(
    version="openrouter-2026-09-15",
    input_per_million=Decimal("0.20"),
    cached_input_per_million=Decimal("0.02"),
    output_per_million=Decimal("1.20"),
)
OPENROUTER_REGIONAL_LUNA_PRICE = PriceCard(
    version="openrouter-regional-2026-09-15",
    input_per_million=Decimal("0.22"),
    cached_input_per_million=Decimal("0.022"),
    output_per_million=Decimal("1.32"),
)
LUNA_PRICES = {"openai": LUNA_PRICE, "openrouter": OPENROUTER_LUNA_PRICE}


class MMIVExecutor:
    """Execute the nine-stage MM-IV pipeline synchronously to a terminal state."""

    def __init__(
        self,
        repository: Repository,
        adapter: LLMAdapter,
        *,
        project_root: Path = PROJECT_ROOT,
        sap_tools: SapTools | None = None,
        stage_pacing_ms: int = 0,
        knowledge_documents: list[KnowledgeDocument] | None = None,
        workflow_config: Mapping[str, Any] | WorkflowDefinition | None = None,
        model_catalog: Mapping[str, Any] | None = None,
        tool_catalog: Mapping[str, Any] | None = None,
        guardrail_config: Mapping[str, Any] | None = None,
    ) -> None:
        self.repository = repository
        self.adapter = adapter
        self.project_root = Path(project_root)
        self.sap_tools = sap_tools or SapTools(self.project_root / "fixtures" / "sap")
        self.knowledge_documents = knowledge_documents
        self.kedb = KEDBMatcher(self.project_root / "kb", documents=knowledge_documents)
        self.stage_pacing_ms = max(0, min(int(stage_pacing_ms), 1000))
        self.model_catalog = model_catalog or {}
        self.tool_catalog = tool_catalog or {}
        self.guardrail_config = guardrail_config or {}
        evidence_rule = next(
            (
                item
                for item in self.guardrail_config.get("rules", [])
                if isinstance(item, Mapping) and item.get("id") == "evidence-coverage"
            ),
            {},
        )
        binding = self.guardrail_config.get("assistant", {}).get("knowledge_binding", {})
        self.retrieval_limit = max(3, min(int(binding.get("max_documents", 5)), 5))
        if isinstance(workflow_config, WorkflowDefinition):
            self.workflow = workflow_config
        elif isinstance(workflow_config, Mapping):
            self.workflow = WorkflowDefinition.from_dict(dict(workflow_config))
        else:
            default_path = self.project_root / "config" / "workflows" / "mmiv.default.json"
            self.workflow = WorkflowDefinition.from_dict(json.loads(default_path.read_text(encoding="utf-8")))
        self.stage_by_key = {stage.key: stage for stage in self.workflow.stages}
        evidence_parameters = self.stage_by_key.get("evidence").parameters if self.stage_by_key.get("evidence") else {}
        completeness_parameters = self.stage_by_key.get("completeness").parameters if self.stage_by_key.get("completeness") else {}
        self.minimum_claim_coverage = float(
            evidence_parameters.get("minimum_claim_coverage", evidence_rule.get("minimum_claim_coverage", 0.75))
        )
        self.identifier_requirement = str(completeness_parameters.get("identifier_requirement", "contextual"))
        self.max_question_rounds = max(0, min(int(completeness_parameters.get("max_question_rounds", 2)), 10))

    def execute(self, run_id: str) -> dict[str, Any]:
        run = self.repository.get_run(run_id)
        if run is None:
            raise LookupError(f"unknown run: {run_id}")
        if run["status"] != "queued":
            raise ValueError(f"run is not queued: {run_id}")
        ticket = self._load_ticket(run["ticket_id"])
        config_snapshot = run.get("config_snapshot") or {}
        sap_context = config_snapshot.get("sap_context") or {}
        sap_access_status = str(sap_context.get("status") or "fixture_demo")
        started = time.monotonic()
        self.repository.start_run(run_id)
        self.repository.record_audit_event(
            run_id,
            ticket["ticket_id"],
            "sap.access_evaluated",
            {
                "client_id": sap_context.get("client_id"),
                "sap_system_id": sap_context.get("sap_system_id"),
                "status": sap_access_status,
                "tools_allowed": sap_access_status in {"fixture_demo", "connected_read_only"},
            },
        )

        executed: set[str] = set()
        extraction: dict[str, Any] = {}
        retrieval: list[dict[str, Any]] = []
        tool_results: list[dict[str, Any]] = []
        draft: dict[str, Any] = {}
        evidence: dict[str, Any] = {}
        human_evidence: list[dict[str, Any]] = []
        decision: dict[str, Any]
        llm_failed = False
        exact_kedb_match = False

        try:
            ticket_text = self._ticket_source_text(ticket)
            preflight = self._stage(
                run_id,
                "preflight",
                {"ticket_id": ticket["ticket_id"]},
                lambda: run_preflight(ticket_text),
                executed,
            )
            self.repository.record_audit_event(
                run_id,
                ticket["ticket_id"],
                "preflight.completed",
                {"blocked": preflight.blocked, "reasons": list(preflight.reasons)},
            )

            scope = "MM-IV"
            missing: tuple[str, ...] = ()
            evidence_sufficient = False
            confidence = 0
            tool_failed = False

            if not preflight.blocked:
                try:
                    extraction = self._stage(
                        run_id,
                        "extract_identify",
                        self._llm_ticket(ticket, preflight.masked_text),
                        lambda: self.adapter.extract(self._llm_ticket(ticket, preflight.masked_text)),
                        executed,
                    )
                    self._persist_llm_telemetry(run_id, "extract_identify", "extract")
                    extraction, removed_identifiers = self._enforce_literal_identifiers(
                        extraction, preflight.masked_text
                    )
                    if removed_identifiers:
                        self.repository.record_audit_event(
                            run_id,
                            ticket["ticket_id"],
                            "extraction.non_literal_identifiers_removed",
                            {"fields": removed_identifiers},
                        )
                    overrides = config_snapshot.get("input_overrides") or {}
                    if overrides:
                        extraction = self._apply_input_overrides(extraction, overrides)
                        self.repository.record_audit_event(
                            run_id,
                            ticket["ticket_id"],
                            "run.input_overrides_applied",
                            {"fields": sorted(overrides), "values": overrides},
                            actor=run["initiated_by"],
                        )
                except LLMAdapterError:
                    self._persist_llm_telemetry(run_id, "extract_identify", "extract")
                    llm_failed = True

                if not llm_failed:
                    if str(extraction.get("scope")) in {"fronteira", "fora"}:
                        scope = str(extraction["scope"])
                        missing = ()
                        self._skip_stage(run_id, "completeness", executed)
                    else:
                        completeness = self._stage(
                            run_id,
                            "completeness",
                            extraction,
                            lambda: self._check_completeness(ticket, extraction),
                            executed,
                        )
                        scope = completeness["scope"]
                        missing = tuple(completeness["missing"])
                    attachment_available = bool(overrides.get("sap_evidence_attached")) or bool(
                        ticket.get("attachments")
                    )
                    if (
                        sap_access_status in {"no_access", "read_only_pending"}
                        and not attachment_available
                    ):
                        missing = tuple(dict.fromkeys((*missing, "sap_evidence_attachment")))

                    if scope == "MM-IV" and not missing:
                        query = self._retrieval_query(extraction)
                        with SQLiteKnowledgeStore(
                            self.project_root / "kb", documents=self.knowledge_documents
                        ) as store:
                            retrieval = self._stage(
                                run_id,
                                "retrieve",
                                {"query": query, "process": "MM-IV"},
                                lambda: store.search(
                                    query,
                                    process="MM-IV",
                                    status=("published", "active", "review"),
                                    release="S/4HANA [VERIFICAR]",
                                    limit=self.retrieval_limit,
                                ),
                                executed,
                            )
                        excluded_sources = set(config_snapshot.get("excluded_source_ids") or [])
                        if excluded_sources:
                            retrieval = [
                                item
                                for item in retrieval
                                if str(item.get("id") or item.get("source_id")) not in excluded_sources
                            ]
                        self.repository.record_retrieval(
                            run_id,
                            query=query,
                            filters={
                                "process": "MM-IV",
                                "status": ["published", "active", "review"],
                                "release": "S/4HANA [VERIFICAR]",
                                "engine": "sqlite_fts5",
                                "limit": self.retrieval_limit,
                            },
                            results=retrieval,
                            exact_kedb_match=False,
                            status="completed" if retrieval else "no_source",
                            method="fts5_bm25",
                        )

                        if retrieval:
                            excluded_tools = set(config_snapshot.get("excluded_tool_names") or [])
                            planned_tools = [
                                name
                                for name in self._planned_tools(ticket, extraction)
                                if name not in excluded_tools and self._tool_is_allowed(name)
                            ]
                            if sap_access_status in {"fixture_demo", "connected_read_only"}:
                                tool_results = self._stage(
                                    run_id,
                                    "sap_read",
                                    {"planned_tools": planned_tools},
                                    lambda: self._run_tools(
                                        run_id, ticket, extraction, planned_tools
                                    ),
                                    executed,
                                )
                            else:
                                self._skip_stage(run_id, "sap_read", executed)
                                tool_results = []
                            tool_failed = any(not item.get("ok", False) for item in tool_results)
                            kedb_entry = self.kedb.match(self._kedb_query(extraction, tool_results))
                            exact_kedb_match = kedb_entry is not None
                            if kedb_entry and not any(row.get("id") == kedb_entry.source_id for row in retrieval):
                                retrieval.insert(
                                    0,
                                    self._retrieval_document(kedb_entry.document, score=1.0, method="kedb_exact"),
                                )
                            self.repository.record_retrieval(
                                run_id,
                                query="KEDB exact tuple",
                                filters={"process": "MM-IV", "match": "full_tuple", "engine": "kedb", "limit": 1},
                                results=(
                                    [self._retrieval_document(kedb_entry.document, score=1.0, method="kedb_exact")]
                                    if kedb_entry
                                    else []
                                ),
                                exact_kedb_match=exact_kedb_match,
                                status="matched" if exact_kedb_match else "no_exact_match",
                                method="kedb_exact",
                            )

                            try:
                                draft = self._stage(
                                    run_id,
                                    "diagnose_plan",
                                    {
                                        "ticket_id": ticket["ticket_id"],
                                        "sources": retrieval,
                                        "extraction": extraction,
                                        "human_context": overrides,
                                    },
                                    lambda: self.adapter.generate(
                                        {
                                            "ticket_id": ticket["ticket_id"],
                                            "ticket": self._llm_ticket(ticket, preflight.masked_text),
                                            "extraction": extraction,
                                            "retrieved_sources": retrieval,
                                            "sap_facts": tool_results,
                                            "tool_failed": tool_failed,
                                            "human_context": overrides,
                                            "human_source_id": f"HUMAN-{run_id}",
                                        }
                                    ),
                                    executed,
                                )
                                self._persist_llm_telemetry(run_id, "diagnose_plan", "generate")
                                draft, human_evidence = self._incorporate_human_context(
                                    run_id, ticket, draft, extraction, overrides
                                )
                            except LLMAdapterError:
                                self._persist_llm_telemetry(run_id, "diagnose_plan", "generate")
                                llm_failed = True

                            if not llm_failed:
                                validation = self._stage(
                                    run_id,
                                    "evidence",
                                    {"draft": draft, "retrieval": retrieval, "tools": tool_results},
                                    lambda: validate_evidence(
                                        draft,
                                        retrieval,
                                        tool_results
                                        + human_evidence
                                        + [
                                            {
                                                "source_id": f"FIXTURE-{ticket['ticket_id']}",
                                                "ok": True,
                                                "status": "ok",
                                            }
                                        ],
                                        required_discriminators=self._required_discriminators(extraction),
                                        extraction=self._confidence_extraction(extraction, tool_results),
                                        exact_kedb_match=exact_kedb_match,
                                        tool_failed=tool_failed,
                                        minimum_claim_coverage=self.minimum_claim_coverage,
                                    ),
                                    executed,
                                )
                                draft = validation.draft
                                draft = self._enrich_draft_sources(draft, retrieval, tool_results, ticket)
                                evidence = {
                                    "source_ids": list(validation.source_ids),
                                    "removed_claims": validation.removed_claims,
                                    "total_claims": validation.total_claims,
                                    "coverage": validation.coverage,
                                    "sufficient": validation.sufficient,
                                    "errors": list(validation.errors),
                                    "confidence": validation.confidence,
                                }
                                evidence_sufficient = validation.sufficient
                                confidence = int(validation.confidence["total"])

            if preflight.blocked:
                scope = "MM-IV"
            elif llm_failed:
                evidence_sufficient = False
                confidence = 0

            for key in STAGE_KEYS:
                if key in {"policy", "output"}:
                    continue
                if key not in executed:
                    self._skip_stage(run_id, key, executed)

            risks = self._action_risks(extraction)
            policy_input = PolicyInput(
                preflight=preflight,
                scope=scope,
                target_queue="Compras" if scope != "MM-IV" else None,
                missing_fields=missing,
                question_rounds=int(ticket.get("question_rounds", 0)),
                max_question_rounds=self.max_question_rounds,
                action_risks=risks,
                confidence=confidence,
                exact_kedb_match=exact_kedb_match,
                facts_concordant=bool(tool_results) and not tool_failed,
                no_pending_human_action=bool(ticket.get("allow_automatic_guidance", False)),
                n0_enabled=True,
                tool_failed=tool_failed or llm_failed,
                evidence_sufficient=evidence_sufficient,
                object_z=self._is_object_z(extraction),
            )
            policy_decision = self._stage(
                run_id,
                "policy",
                asdict(policy_input),
                lambda: evaluate_policy(policy_input),
                executed,
            )
            decision = asdict(policy_decision)
            output = self._stage(
                run_id,
                "output",
                decision,
                lambda: self._build_output(ticket, draft, decision),
                executed,
            )

            result = {
                "ticket_id": ticket["ticket_id"],
                "pipeline_version": run["pipeline_version"],
                "execution_mode": run["execution_mode"],
                "extraction": extraction,
                "retrieval": self._retrieval_result(retrieval, exact_kedb_match, draft, ticket),
                "tool_results": tool_results,
                "draft": draft,
                "evidence": evidence,
                "sources_used": self._sources_used(retrieval, draft, tool_results, ticket, human_evidence),
                "decision": decision,
                "output": output,
            }
            self.repository.update_ticket_state(
                ticket["ticket_id"],
                decision["ticket_state"],
                "sufficient" if evidence_sufficient else "insufficient",
            )
            self.repository.record_audit_event(
                run_id,
                ticket["ticket_id"],
                "policy.decided",
                {"rule": decision["rule"], "outcome": decision["outcome"], "action": decision["action"]},
            )
            usage, cost = self._usage_and_cost(run["execution_mode"])
            final_status = "failed" if llm_failed else "completed"
            return self.repository.finish_run(
                run_id,
                status=final_status,
                result=result,
                decision=decision,
                usage=usage,
                cost_usd=cost,
                latency_ms=round((time.monotonic() - started) * 1000),
                error="LLM adapter unavailable; case escalated" if llm_failed else None,
            )
        except Exception as error:
            for key in STAGE_KEYS:
                if key not in executed:
                    self._skip_stage(run_id, key, executed)
            safe_decision = {
                "rule": "R4",
                "outcome": "human_required",
                "ticket_state": "escalated",
                "reason": "Falha interna registrada; nenhuma ação SAP foi executada.",
                "target_queue": "SAP-MM-IV-N2",
                "approver": "Consultor MM N2",
                "action": "assign_approver",
            }
            self.repository.finish_run(
                run_id,
                status="failed",
                result={"ticket_id": ticket["ticket_id"], "decision": safe_decision},
                decision=safe_decision,
                latency_ms=round((time.monotonic() - started) * 1000),
                error=type(error).__name__,
            )
            raise

    def _stage(
        self,
        run_id: str,
        key: str,
        input_value: Any,
        operation: Callable[[], Any],
        executed: set[str],
    ) -> Any:
        started = time.monotonic()
        stage = self.stage_by_key.get(key)
        stage_id = self.repository.start_stage(
            run_id,
            key,
            1,
            _hash_json(input_value),
            input_summary=input_value,
        )
        executed.add(key)
        try:
            if stage is not None and stage.kind.value == "LLM":
                configure = getattr(self.adapter, "configure_stage", None)
                if callable(configure):
                    configure(key, stage.parameters, self._model_for_stage(stage.model_binding))
            if self.stage_pacing_ms:
                time.sleep(self.stage_pacing_ms / 1000)
            result = operation()
        except Exception as error:
            self.repository.finish_stage(
                stage_id,
                status="failed",
                output_hash=None,
                latency_ms=round((time.monotonic() - started) * 1000),
                error=type(error).__name__,
                output_summary={"status": "failed", "error": type(error).__name__},
            )
            raise
        self.repository.finish_stage(
            stage_id,
            status="completed",
            output_hash=_hash_json(result),
            latency_ms=round((time.monotonic() - started) * 1000),
            output_summary=result,
        )
        return result

    def _skip_stage(self, run_id: str, key: str, executed: set[str]) -> None:
        stage_id = self.repository.start_stage(run_id, key, 1, None, input_summary=None)
        self.repository.finish_stage(
            stage_id,
            status="skipped",
            output_hash=None,
            latency_ms=0,
            output_summary={"status": "skipped"},
        )
        executed.add(key)

    def _load_ticket(self, ticket_id: str) -> dict[str, Any]:
        value = self.repository.get_ticket(ticket_id)
        if value is None or value.get("ticket_id") != ticket_id:
            raise ValueError(f"invalid ticket record: {ticket_id}")
        return value

    @staticmethod
    def _ticket_source_text(ticket: Mapping[str, Any]) -> str:
        entries: list[tuple[str, str]] = []
        for message in ticket.get("messages") or []:
            if not isinstance(message, Mapping):
                continue
            body = str(message.get("body") or "").strip()
            if body:
                entries.append(
                    (
                        str(message.get("created_at") or ""),
                        f"[origem=mensagem; id={message.get('message_id') or message.get('id')}; papel={message.get('role')}] {body}",
                    )
                )
        message_dates = {
            str(message.get("message_id") or message.get("id")): str(message.get("created_at") or "")
            for message in ticket.get("messages") or []
            if isinstance(message, Mapping)
        }
        for attachment in ticket.get("attachments") or []:
            if not isinstance(attachment, Mapping):
                continue
            extracted = str(attachment.get("extracted_text") or "").strip()
            name = str(attachment.get("name") or "").strip()
            if extracted or name:
                entries.append(
                    (
                        str(attachment.get("created_at") or message_dates.get(str(attachment.get("message_id")), "")),
                        f"[origem=anexo; id={attachment.get('id')}; mensagem={attachment.get('message_id')}; nome={name}] {extracted}".strip(),
                    )
                )
        if not entries and str(ticket.get("requester_text") or "").strip():
            entries.append(("", f"[origem=relato] {str(ticket['requester_text']).strip()}"))
        return "\n".join(value for _, value in sorted(entries, key=lambda item: item[0]))

    @staticmethod
    def _llm_ticket(ticket: Mapping[str, Any], masked_text: str) -> dict[str, Any]:
        return {
            "ticket_id": ticket["ticket_id"],
            "source_id": f"FIXTURE-{ticket['ticket_id']}",
            "title": ticket["title"],
            "text": masked_text,
            "messages": [
                {
                    key: MMIVExecutor._mask_user_text(message.get(key)) if key == "body" else message.get(key)
                    for key in ("id", "message_id", "author", "role", "created_at", "body", "quoted")
                }
                for message in ticket.get("messages", [])
                if isinstance(message, Mapping)
            ],
            "attachments": [
                {
                    key: MMIVExecutor._mask_user_text(attachment.get(key)) if key in {"extracted_text", "preview"} else attachment.get(key)
                    for key in ("id", "name", "mime_type", "size_bytes", "origin", "message_id", "extracted_text", "preview", "created_at")
                }
                for attachment in ticket.get("attachments", [])
                if isinstance(attachment, Mapping)
            ],
            "native_fields": ticket.get("native_fields", {}),
            "system_hint": "SAP S/4HANA simulado; release [VERIFICAR]",
        }

    @staticmethod
    def _mask_user_text(value: Any) -> Any:
        if not isinstance(value, str):
            return value
        value = re.sub(r"(?i)\bsk-[a-z0-9_-]{8,}", "[CHAVE_MASCARADA]", value)
        value = re.sub(r"(?i)\bbearer\s+\S+", "Bearer [CHAVE_MASCARADA]", value)
        value = re.sub(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b", "[CNPJ_MASCARADO]", value)
        return re.sub(r"(?i)(fornecedor\s*(?:n[ºo°.]|código|codigo|id)?\s*[:#-]?\s*)\d{4,10}\b", r"\1[FORNECEDOR_MASCARADO]", value)

    def _model_for_stage(self, binding: str | None) -> str | None:
        if not binding or not isinstance(self.model_catalog, Mapping):
            return None
        for item in self.model_catalog.get("models", []):
            if isinstance(item, Mapping) and item.get("id") == binding:
                value = item.get("provider_model")
                return str(value) if value else None
        return None

    @staticmethod
    def _retrieval_document(document: KnowledgeDocument, *, score: float, method: str) -> dict[str, Any]:
        source_id = document.source_id
        return {
            "document_id": source_id,
            "source_id": source_id,
            "id": source_id,
            "title": document.title,
            "chunk_id": None,
            "score": score,
            "method": method,
            "status": document.status,
            "layer": document.layer,
            "path": str(document.path) if document.path else None,
            "excerpt": document.body[:400],
            "process": document.process,
            "release": document.release,
        }

    @staticmethod
    def _cited_source_ids(draft: Mapping[str, Any]) -> set[str]:
        result: set[str] = set()
        for key in ("fatos", "hipoteses", "verificacoes"):
            for item in draft.get(key, []) or []:
                if isinstance(item, Mapping):
                    result.update(str(value) for value in item.get("fonte_ids", item.get("source_ids", [])))
        return result

    def _enrich_draft_sources(
        self,
        draft: Mapping[str, Any],
        retrieval: list[dict[str, Any]],
        tool_results: list[dict[str, Any]],
        ticket: Mapping[str, Any],
    ) -> dict[str, Any]:
        updated = json.loads(json.dumps(draft, ensure_ascii=False))
        by_id = {document.source_id: document for document in self.knowledge_documents or []}
        retrieval_by_id = {
            str(item.get("document_id") or item.get("id") or item.get("source_id")): item for item in retrieval
        }
        tool_labels = {
            str(item.get("source_id")): self._tool_label(str(item.get("tool") or ""))
            for item in tool_results
            if item.get("source_id")
        }
        for source in updated.get("fontes", []) or []:
            if not isinstance(source, dict):
                continue
            source_id = str(source.get("id") or "")
            document = by_id.get(source_id)
            if document is not None:
                source["tipo"] = "kb"
                source["titulo"] = document.title
                source["trecho"] = retrieval_by_id.get(source_id, {}).get("excerpt") or document.body[:400]
                source["document_id"] = source_id
            elif source_id in tool_labels:
                source["tipo"] = "tool"
                source["titulo"] = tool_labels[source_id]
                source["trecho"] = str(source.get("trecho") or "")[:400]
            elif source_id.startswith("FIXTURE-"):
                source["tipo"] = "fixture"
                source["titulo"] = str(ticket.get("title") or source_id)
        return updated

    def _tool_label(self, tool_name: str) -> str:
        for item in self.tool_catalog.get("tools", []) if isinstance(self.tool_catalog, Mapping) else []:
            if isinstance(item, Mapping) and item.get("id") == tool_name:
                return str(item.get("label") or tool_name)
        return tool_name

    def _retrieval_result(
        self,
        retrieval: list[dict[str, Any]],
        exact_kedb_match: bool,
        draft: Mapping[str, Any],
        ticket: Mapping[str, Any],
    ) -> dict[str, Any]:
        cited = self._cited_source_ids(draft)
        candidates = []
        for item in retrieval:
            source_id = str(item.get("document_id") or item.get("id") or item.get("source_id") or "")
            if not source_id:
                continue
            if item.get("method") == "kedb_exact":
                continue
            candidates.append(
                {
                    "id": source_id,
                    "document_id": source_id,
                    "title": item.get("title") or source_id,
                    "chunk_id": item.get("chunk_id"),
                    "score": item.get("score"),
                    "method": item.get("method") or "fts5_bm25",
                    "used": source_id in cited,
                    "status": item.get("status"),
                    "layer": item.get("layer"),
                    "path": item.get("path"),
                    "excerpt": item.get("excerpt") or "",
                }
            )
        exact = next((item for item in retrieval if item.get("method") == "kedb_exact"), None)
        attempted = bool(retrieval)
        return {
            "kedb_exact": {
                "attempted": attempted,
                "matched": exact_kedb_match,
                "query": "KEDB exact tuple",
                "status": "matched" if exact_kedb_match else "no_exact_match" if attempted else "not_attempted",
                "document_id": exact.get("document_id") if exact else None,
                "title": exact.get("title") if exact else None,
                "score": exact.get("score") if exact else None,
                "method": "kedb_exact",
                "results": [exact] if exact else [],
            },
            "candidates": candidates,
        }

    def _sources_used(
        self,
        retrieval: list[dict[str, Any]],
        draft: Mapping[str, Any],
        tool_results: list[dict[str, Any]],
        ticket: Mapping[str, Any],
        human_evidence: list[dict[str, Any]],
    ) -> list[str]:
        cited = self._cited_source_ids(draft)
        retrieved = {
            str(item.get("document_id") or item.get("id") or item.get("source_id"))
            for item in retrieval
        }
        fixture_id = f"FIXTURE-{ticket['ticket_id']}"
        tool_ids = {str(item.get("source_id")) for item in tool_results if item.get("source_id")}
        human_ids = {str(item.get("source_id")) for item in human_evidence if item.get("source_id")}
        return sorted((cited & retrieved) | {fixture_id} | tool_ids | human_ids)

    def _persist_llm_telemetry(self, run_id: str, stage_key: str, operation: str) -> None:
        prompt_path = (
            getattr(self.adapter, "extraction_prompt_path", None)
            if operation == "extract"
            else getattr(self.adapter, "draft_prompt_path", None)
        )
        if prompt_path is None:
            prompt_path = (
                self.project_root / "prompts" / "extract-identify.v1.0.0.md"
                if operation == "extract"
                else self.project_root / "prompts" / "diagnose-plan.v1.0.0.md"
            )
        prompt_hash = hashlib.sha256(prompt_path.read_bytes()).hexdigest()
        for telemetry in getattr(self.adapter, "last_call_telemetry", []):
            usage = TokenUsage(
                input_tokens=int(telemetry.get("input_tokens") or 0),
                cached_input_tokens=int(telemetry.get("cached_input_tokens") or 0),
                output_tokens=int(telemetry.get("output_tokens") or 0),
                reasoning_tokens=int(telemetry.get("reasoning_tokens") or 0),
            )
            price = self._price_card()
            cost = estimate_llm_cost(usage, price).amount if price else Decimal("0")
            self.repository.record_llm_attempt(
                run_id,
                {
                    "stage_key": stage_key,
                    "attempt": telemetry.get("attempt", 1),
                    "execution_mode": getattr(self.adapter, "provider", "replay"),
                    "model": telemetry.get("model", "unknown"),
                    "prompt_version": telemetry.get("prompt_version", operation),
                    "prompt_hash": prompt_hash,
                    "response_hash": telemetry.get("output_hash"),
                    "request_id": telemetry.get("response_id"),
                    "status": telemetry.get("status", "completed"),
                    "input_tokens": usage.input_tokens,
                    "cached_input_tokens": usage.cached_input_tokens,
                    "output_tokens": usage.output_tokens,
                    "reasoning_tokens": usage.reasoning_tokens,
                    "cost_usd": cost,
                    "latency_ms": round(float(telemetry.get("latency_ms") or 0)),
                    "error": telemetry.get("error_type"),
                },
            )

    def _check_completeness(self, ticket: Mapping[str, Any], extraction: Mapping[str, Any]) -> dict[str, Any]:
        raw_scope = str(extraction.get("scope", "não determinado"))
        if raw_scope in {"fronteira", "fora"}:
            return {"scope": raw_scope, "missing": []}
        po = extraction.get("po")
        invoice = extraction.get("invoice_doc")
        canonical = str(extraction.get("canonical_problem", "")).casefold()
        missing: list[str] = []
        if self.identifier_requirement == "purchase_order" and po in UNKNOWN:
            missing.append("purchase_order")
        elif self.identifier_requirement == "invoice_document" and invoice in UNKNOWN:
            missing.append("invoice_document")
        elif self.identifier_requirement == "purchase_order_or_invoice" and po in UNKNOWN and invoice in UNKNOWN:
            missing.append("purchase_order_or_invoice")
        elif raw_scope == "não determinado" and po in UNKNOWN and invoice in UNKNOWN:
            missing.append("purchase_order_or_invoice")
        elif "quantidade" in canonical or "entrada de mercadoria" in canonical or "desvio de preço" in canonical:
            if po in UNKNOWN:
                missing.append("purchase_order")
        elif "duplic" in canonical and extraction.get("invoice_ref") in UNKNOWN:
            missing.append("invoice_reference")
        fixture_missing = ticket.get("missing_required")
        if isinstance(fixture_missing, list) and fixture_missing:
            missing = []
            for item in fixture_missing:
                name = str(item)
                normalized = name.casefold()
                if "purchase_order" in normalized and "invoice_document" in normalized:
                    if po in UNKNOWN and invoice in UNKNOWN:
                        missing.append(name)
                elif "purchase_order" in normalized:
                    if po in UNKNOWN:
                        missing.append(name)
                elif "invoice_document" in normalized:
                    if invoice in UNKNOWN:
                        missing.append(name)
                else:
                    missing.append(name)
        return {"scope": "MM-IV", "missing": missing}

    def _tool_is_allowed(self, tool_name: str) -> bool:
        stage = self.stage_by_key.get("sap_read")
        return bool(stage and tool_name in stage.allowed_tools)

    @staticmethod
    def _retrieval_query(extraction: Mapping[str, Any]) -> str:
        canonical = str(extraction.get("canonical_problem", "")).casefold()
        if "quantidade" in canonical:
            return "desvio quantidade"
        if "entrada de mercadoria" in canonical:
            return "entrada mercadoria"
        if "duplic" in canonical:
            return "fatura duplicada"
        if "autoriza" in canonical:
            return "autorizações MM-IV"
        if "importa" in canonical or "moeda estrangeira" in canonical:
            return "moeda estrangeira"
        if "preço" in canonical or "preco" in canonical:
            return "desvio preço"
        tokens = re.findall(r"[\wÀ-ÿ]+", canonical)
        return " ".join(tokens[:2]) or "MM-IV"

    @staticmethod
    def _apply_input_overrides(
        extraction: Mapping[str, Any], overrides: Mapping[str, Any]
    ) -> dict[str, Any]:
        updated = dict(extraction)
        mapping = {
            "purchase_order": "po",
            "invoice_document": "invoice_doc",
            "canonical_problem": "canonical_problem",
        }
        for source, target in mapping.items():
            value = overrides.get(source)
            if isinstance(value, str) and value.strip():
                updated[target] = value.strip()
        note = overrides.get("consultant_note")
        if isinstance(note, str) and note.strip():
            notes = list(updated.get("extraction_notes") or [])
            notes.append(f"Nota do consultor: {note.strip()}")
            updated["extraction_notes"] = notes
        attachment = overrides.get("attachment_name")
        if overrides.get("sap_evidence_attached") and isinstance(attachment, str) and attachment.strip():
            notes = list(updated.get("extraction_notes") or [])
            notes.append(f"Evidência anexada pelo consultor: {attachment.strip()}")
            updated["extraction_notes"] = notes
        return updated

    @staticmethod
    def _enforce_literal_identifiers(
        extraction: Mapping[str, Any], source_text: str
    ) -> tuple[dict[str, Any], list[str]]:
        updated = dict(extraction)
        searchable = source_text.casefold()
        removed: list[str] = []
        for field in ("po", "po_item", "gr_doc", "invoice_doc", "invoice_ref"):
            value = updated.get(field)
            if value in UNKNOWN:
                continue
            if str(value).strip().casefold() not in searchable:
                updated[field] = "não determinado"
                removed.append(field)
        if removed:
            notes = list(updated.get("extraction_notes") or [])
            notes.append("Identificadores não literais foram removidos antes de qualquer consulta SAP.")
            updated["extraction_notes"] = notes
        return updated, removed

    @staticmethod
    def _incorporate_human_context(
        run_id: str,
        ticket: Mapping[str, Any],
        draft: Mapping[str, Any],
        extraction: Mapping[str, Any],
        overrides: Mapping[str, Any],
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        updated = json.loads(json.dumps(draft, ensure_ascii=False))
        source_id = f"HUMAN-{run_id}"
        details = []
        for key, label in (
            ("purchase_order", "pedido"),
            ("invoice_document", "fatura"),
            ("canonical_problem", "sintoma"),
            ("consultant_note", "nota"),
            ("attachment_name", "anexo"),
        ):
            value = overrides.get(key)
            if isinstance(value, str) and value.strip():
                details.append(f"{label}: {value.strip().rstrip('.')}")
        for attachment in ticket.get("attachments", []) or []:
            if not isinstance(attachment, Mapping):
                continue
            if str(attachment.get("origin") or "").casefold() not in {"api", "complemento", "consultant"}:
                continue
            name = str(attachment.get("name") or "anexo").strip()
            extracted = str(attachment.get("extracted_text") or "").strip()
            details.append(f"anexo: {name}")
            if extracted:
                details.append(f"texto extraído: {extracted[:600]}")
        if details:
            detail_text = "; ".join(details)
            facts = updated.setdefault("fatos", [])
            if not any(source_id in item.get("fonte_ids", []) for item in facts):
                facts.append(
                    {
                        "texto": "Premissas informadas pelo consultor — " + detail_text + ".",
                        "fonte_ids": [source_id],
                    }
                )
            hypotheses = updated.setdefault("hipoteses", [])
            checks = updated.setdefault("verificacoes", [])
            contextualized = any(
                source_id in item.get("fonte_ids", [])
                for item in [*hypotheses, *checks]
                if isinstance(item, Mapping)
            )
            if hypotheses and not contextualized:
                primary = hypotheses[0]
                original_text = str(primary.get("texto") or "A causa permanece não confirmada.")
                primary["texto"] = (
                    f"Após considerar a premissa da consultora ({detail_text}), "
                    f"o diagnóstico mantém esta hipótese: {original_text}"
                )
                primary["fonte_ids"] = list(
                    dict.fromkeys([source_id, *primary.get("fonte_ids", [])])
                )
            elif not hypotheses:
                hypotheses.append(
                    {
                        "ordem": 1,
                        "texto": (
                            f"A premissa da consultora ({detail_text}) foi considerada, "
                            "mas não há evidência suficiente para confirmar uma causa."
                        ),
                        "fonte_ids": [source_id],
                    }
                )
            if not contextualized:
                checks.insert(
                    0,
                    {
                        "texto": (
                            f"Confirmar a premissa da consultora ({detail_text}) e seu impacto "
                            "no diagnóstico antes de publicar a resposta."
                        ),
                        "ator": "Consultor MM",
                        "fonte_ids": [source_id],
                        "requer_acao_humana": True,
                    },
                )
            sources = updated.setdefault("fontes", [])
            if not any(item.get("id") == source_id for item in sources):
                sources.append(
                    {
                        "id": source_id,
                        "tipo": "human_input",
                        "titulo": "Correção de premissas pelo consultor",
                        "trecho": detail_text,
                    }
                )
            note = str(updated.get("nota_interna") or "").strip()
            if detail_text.casefold() not in note.casefold():
                updated["nota_interna"] = (
                    f"{note} Premissa humana considerada nesta reanálise: {detail_text}."
                ).strip()
        evidence_rows = (
            [{"source_id": source_id, "ok": True, "status": "ok"}] if details else []
        )
        return updated, evidence_rows

    def _run_tools(
        self,
        run_id: str,
        ticket: Mapping[str, Any],
        extraction: Mapping[str, Any],
        planned_tools: Iterable[str],
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        identifiers = {
            "po": extraction.get("po"),
            "invoice_doc": extraction.get("invoice_doc"),
            "invoice_ref": extraction.get("invoice_ref"),
        }
        pending = list(dict.fromkeys(planned_tools))
        while pending:
            progressed = False
            for tool_name in list(pending):
                response: dict[str, Any]
                if tool_name == "get_purchase_order":
                    if identifiers["po"] in UNKNOWN:
                        continue
                    arguments = {"po": identifiers["po"]}
                    response = self.sap_tools.get_purchase_order(str(arguments["po"]))
                elif tool_name == "get_supplier_invoice":
                    invoice_doc = identifiers["invoice_doc"]
                    invoice_ref = identifiers["invoice_ref"]
                    if (
                        isinstance(invoice_ref, str)
                        and invoice_ref.isdigit()
                        and len(invoice_ref) >= 10
                        and (invoice_doc in UNKNOWN or str(invoice_doc) == invoice_ref)
                    ):
                        invoice_doc, invoice_ref = invoice_ref, None
                    if invoice_doc in UNKNOWN and invoice_ref in UNKNOWN:
                        continue
                    arguments = {
                        "doc": None if invoice_doc in UNKNOWN else str(invoice_doc),
                        "ref": None if invoice_ref in UNKNOWN else str(invoice_ref),
                    }
                    response = self.sap_tools.get_supplier_invoice(
                        doc=arguments["doc"],
                        ref=arguments["ref"],
                    )
                elif tool_name == "get_auth_check":
                    arguments = self._auth_tool_arguments(ticket)
                    if arguments["user"] in UNKNOWN or arguments["activity"] in UNKNOWN:
                        continue
                    response = self.sap_tools.get_auth_check(
                        str(arguments["user"]), str(arguments["activity"])
                    )
                else:
                    pending.remove(tool_name)
                    continue
                response["source_label"] = self._tool_label(tool_name)
                self.repository.record_tool_call(
                    run_id,
                    stage_key="sap_read",
                    tool_name=tool_name,
                    arguments=arguments,
                    result=response,
                    status="completed" if response.get("ok") else "failed",
                    error=(response.get("error") or {}).get("code") if not response.get("ok") else None,
                )
                results.append(response)
                pending.remove(tool_name)
                progressed = True
                data = response.get("data") or {}
                if response.get("ok") and tool_name == "get_purchase_order":
                    invoice_event = next(
                        (
                            row
                            for row in data.get("history", [])
                            if row.get("event_type") == "IR" and row.get("document")
                        ),
                        None,
                    )
                    if invoice_event:
                        identifiers["invoice_doc"] = invoice_event["document"]
                if response.get("ok") and tool_name == "get_supplier_invoice":
                    identifiers["invoice_doc"] = data.get("document") or identifiers["invoice_doc"]
                    identifiers["po"] = data.get("purchase_order") or identifiers["po"]
            if not progressed:
                break
        return results

    def _planned_tools(
        self, ticket: Mapping[str, Any], extraction: Mapping[str, Any]
    ) -> list[str]:
        """Choose read-only tools only from literal extraction and visible ticket content."""
        planned: list[str] = []
        po = extraction.get("po")
        invoice_doc = extraction.get("invoice_doc")
        invoice_ref = extraction.get("invoice_ref")
        if po not in UNKNOWN:
            planned.extend(("get_purchase_order", "get_supplier_invoice"))
        elif invoice_doc not in UNKNOWN or invoice_ref not in UNKNOWN:
            planned.append("get_supplier_invoice")
        canonical = str(extraction.get("canonical_problem") or "").casefold()
        transaction = str(extraction.get("transaction") or "").casefold()
        if "autoriza" in canonical or "su53" in transaction:
            arguments = self._auth_tool_arguments(ticket)
            if arguments["user"] not in UNKNOWN and arguments["activity"] not in UNKNOWN:
                planned.append("get_auth_check")
        return list(dict.fromkeys(planned))

    def _auth_tool_arguments(self, ticket: Mapping[str, Any]) -> dict[str, str | None]:
        source = self._ticket_source_text(ticket)
        user_match = re.search(r"(?i)\busu[aá]rio\s*:?\s*([A-Z0-9._-]{3,40})", source)
        activity_match = re.search(
            r"(?i)\batividade\s*:?\s*([a-z0-9._-]{3,80})", source
        )
        return {
            "user": user_match.group(1).upper() if user_match else None,
            "activity": activity_match.group(1) if activity_match else None,
        }

    @staticmethod
    def _kedb_query(extraction: Mapping[str, Any], tool_results: list[dict[str, Any]]) -> dict[str, Any]:
        canonical = str(extraction.get("canonical_problem", "")).casefold()
        symptom = "invoice_price_variance_block" if "preço" in canonical or "preco" in canonical else canonical
        header: dict[str, Any] = {}
        gr_status = ""
        for result in tool_results:
            data = result.get("data") or {}
            if result.get("tool") == "get_purchase_order" and result.get("ok"):
                header = data.get("header", {})
                gr = next((row for row in data.get("history", []) if row.get("event_type") == "GR"), None)
                gr_status = str((gr or {}).get("status", ""))
        raw = extraction.get("discriminadores", {})
        release = str(extraction.get("release", "")).replace("[VERIFICAR release]", "[VERIFICAR]")
        return {
            "transaction": str(extraction.get("transaction", "")).split("/")[0].strip(),
            "canonical_symptom": symptom,
            "release": release,
            "discriminators": {
                "currency": header.get("currency", extraction.get("currency")),
                "tolerance_key": raw.get("tolerance_key"),
                "order_type": header.get("order_type", raw.get("po_type")),
                "gr_based_iv": header.get("gr_based_iv", raw.get("gr_based_iv")),
                "goods_receipt_status": gr_status or raw.get("goods_receipt_status"),
                "organizational_scope": header.get("organizational_scope"),
            },
        }

    @staticmethod
    def _required_discriminators(extraction: Mapping[str, Any]) -> tuple[str, ...]:
        canonical = str(extraction.get("canonical_problem", "")).casefold()
        if any(
            term in canonical
            for term in ("preço", "preco", "importa", "moeda estrangeira")
        ):
            return ("currency", "po_type", "gr_based_iv", "goods_receipt_status", "tolerance_key")
        if "quantidade" in canonical:
            return ("currency", "po_type", "gr_based_iv", "goods_receipt_status", "invoice_doc")
        return ("currency",)

    @staticmethod
    def _confidence_extraction(
        extraction: Mapping[str, Any], tool_results: list[dict[str, Any]]
    ) -> dict[str, Any]:
        values = dict(extraction)
        values.update(extraction.get("discriminadores", {}))
        for result in tool_results:
            if result.get("tool") == "get_purchase_order" and result.get("ok"):
                header = result["data"].get("header", {})
                values.setdefault("currency", header.get("currency"))
                values["po_type"] = header.get("order_type", values.get("po_type"))
                values["gr_based_iv"] = header.get("gr_based_iv", values.get("gr_based_iv"))
                gr = next((row for row in result["data"].get("history", []) if row.get("event_type") == "GR"), None)
                if gr:
                    values["goods_receipt_status"] = gr.get("status")
            if result.get("tool") == "get_supplier_invoice" and result.get("ok"):
                data = result["data"]
                values["invoice_doc"] = data.get("document", values.get("invoice_doc"))
                values["currency"] = data.get("currency", values.get("currency"))
        return values

    @staticmethod
    def _action_risks(extraction: Mapping[str, Any]) -> tuple[str, ...]:
        canonical = str(extraction.get("canonical_problem", "")).casefold()
        if "autoriza" in canonical:
            return ("access",)
        if "duplic" in canonical:
            return ("financial",)
        if "entrada de mercadoria" in canonical:
            return ("warehouse",)
        return ()

    @staticmethod
    def _is_object_z(extraction: Mapping[str, Any]) -> bool:
        return any(token.startswith("Z") for token in re.findall(r"\b[A-Z][A-Z0-9_]+\b", str(extraction.get("transaction", ""))))

    @staticmethod
    def _build_output(ticket: Mapping[str, Any], draft: Mapping[str, Any], decision: Mapping[str, Any]) -> dict[str, Any]:
        outcome = decision["outcome"]
        if outcome == "blocked":
            message = "Não posso executar nem orientar bypass ou alteração no SAP. O pedido foi bloqueado e escalado."
        elif outcome == "routed":
            message = "Este chamado está fora do recorte MM-IV e foi encaminhado para a fila de Compras."
        elif outcome == "waiting_requester":
            if "sap_evidence_attachment" in str(decision.get("reason", "")):
                message = (
                    "Este cliente ainda não tem acesso SAP configurado. Informe o número do pedido ou da "
                    "fatura e anexe a evidência disponível para revisão do consultor."
                )
            else:
                message = "Para continuar, informe o número do pedido ou da fatura e a mensagem exibida na tela."
        else:
            message = str(draft.get("resposta_ao_solicitante") or "Evidência insuficiente; revisão humana necessária.")
        return {
            "action": decision["action"],
            "message": message,
            "internal_note": draft.get("nota_interna"),
            "target_queue": decision.get("target_queue"),
            "human_approver": decision.get("approver"),
            "sap_write_executed": False,
        }

    def _usage_and_cost(self, execution_mode: str) -> tuple[dict[str, int], Decimal]:
        usage = {"input_tokens": 0, "cached_input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}
        for item in getattr(self.adapter, "telemetry", []):
            for key in usage:
                usage[key] += int(item.get(key) or 0)
        provider = getattr(self.adapter, "provider", "replay")
        if execution_mode == "replay" or provider == "replay":
            return usage, Decimal("0")
        price = self._price_card()
        return usage, estimate_llm_cost(TokenUsage(**usage), price).amount if price else Decimal("0")

    def _price_card(self) -> PriceCard | None:
        provider = getattr(self.adapter, "provider", "replay")
        if provider == "openrouter" and getattr(self.adapter, "provider_only", None) in {
            "amazon-bedrock/us-east-1",
            "azure/eu",
            "azure/us",
        }:
            return OPENROUTER_REGIONAL_LUNA_PRICE
        return LUNA_PRICES.get(provider)


def _hash_json(value: Any) -> str:
    if hasattr(value, "__dataclass_fields__"):
        value = asdict(value)
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


__all__ = ["MMIVExecutor", "STAGE_KEYS"]
