from __future__ import annotations

import atexit
import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Annotated, Callable, Literal

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .configuration import (
    LLM_PROVIDERS,
    LLM_REASONING_EFFORTS,
    WORKFLOW_STAGE_LABELS,
    ConfigurationStore,
    mask_secret,
)
from .executor import MMIVExecutor
from .knowledge import KEDBKey, SQLiteKnowledgeStore, KnowledgeDocument, load_documents
from .llm import LLMAdapter, LLMAdapterError, LLMConfigurationError, LLMRequestError, create_llm_adapter
from .repository import Repository, default_database_url


class RunInputOverrides(BaseModel):
    purchase_order: str | None = Field(default=None, max_length=40)
    invoice_document: str | None = Field(default=None, max_length=40)
    canonical_problem: str | None = Field(default=None, max_length=240)
    consultant_note: str | None = Field(default=None, max_length=2000)
    sap_evidence_attached: bool = False
    attachment_name: str | None = Field(default=None, max_length=240)


class RunRequest(BaseModel):
    pipeline_version: str = Field(min_length=1, max_length=120)
    initiated_by: str = Field(min_length=1, max_length=120)
    execution_mode: Literal["replay", "live"] = "live"
    input_overrides: RunInputOverrides | None = None
    excluded_source_ids: list[str] = Field(default_factory=list, max_length=40)
    excluded_tool_names: list[str] = Field(default_factory=list, max_length=20)


class HumanActionRequest(BaseModel):
    action: Literal["approve", "edit", "reject", "escalate", "send_information_request"]
    actor: str = Field(min_length=1, max_length=120)
    response_text: str | None = Field(default=None, max_length=8000)
    reason: str | None = Field(default=None, max_length=1000)
    target_queue: str | None = Field(default=None, max_length=120)


class RunFeedbackRequest(BaseModel):
    kind: Literal["retrieval_irrelevant", "tool_irrelevant"]
    target_id: str = Field(min_length=1, max_length=160)
    actor: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=3, max_length=1000)


class KnowledgeDocumentRequest(BaseModel):
    id: str = Field(pattern=r"^(?:KB|FC)-[A-Z0-9-]{3,48}$")
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=20, max_length=20000)
    process: Literal["MM-IV"] = "MM-IV"
    group: str = Field(default="MM-IV", min_length=2, max_length=80)
    transactions: list[str] = Field(default_factory=list, max_length=12)
    release: str = Field(default="não confirmado", min_length=2, max_length=120)
    status: Literal["draft", "review", "published"] = "draft"
    preset: Literal["kedb_entry", "runbook_markdown", "sap_help_html", "pdf_reference", "scope_policy"] = "runbook_markdown"
    owner: str = Field(min_length=2, max_length=120)
    sources: list[str] = Field(default_factory=list, max_length=12)
    kedb_key: dict[str, object] | None = None


class PromptVersionRequest(BaseModel):
    content: str = Field(min_length=200, max_length=30000)
    edited_by: str = Field(min_length=2, max_length=120)
    change_note: str = Field(min_length=3, max_length=300)


class LLMSettingsRequest(BaseModel):
    provider: Literal["openai", "openrouter", "replay"]
    model: str = Field(min_length=1, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
    api_key: str | None = Field(default=None, max_length=1000)
    reasoning_effort: Literal["low", "medium", "high"] | None = None
    timeout_seconds: int | None = Field(default=None, ge=1, le=300)


class WorkflowStageUpdateRequest(BaseModel):
    kind: str | None = None
    parameters: dict[str, object] | None = None
    model_binding: str | None = None
    allowed_tools: list[str] | None = None
    knowledge_groups: list[str] | None = None
    prompt_content: str | None = Field(default=None, min_length=200, max_length=30000)
    edited_by: str = Field(min_length=2, max_length=120)
    change_note: str | None = Field(default=None, min_length=3, max_length=300)


class IntegrationUpdateRequest(BaseModel):
    display_name: str | None = Field(default=None, min_length=2, max_length=200)
    capture: dict[str, object] | None = None
    start_policy: str | None = Field(default=None, max_length=40)
    runtime_mode: str | None = Field(default=None, max_length=40)
    automation_outcome: str | None = Field(default=None, max_length=80)
    pipeline_version: str | None = Field(default=None, max_length=120)
    status: str | None = Field(default=None, max_length=40)
    endpoint_url: str | None = Field(default=None, max_length=500)
    secret: str | None = Field(default=None, max_length=1000)


class SapSystemUpdateRequest(BaseModel):
    sap_system_id: str | None = Field(default=None, max_length=120)
    tenant_id: str | None = Field(default=None, max_length=120)
    destination_ref: str | None = Field(default=None, max_length=300)
    access_mode: str | None = Field(default=None, max_length=40)
    status: str | None = Field(default=None, max_length=40)
    credential_ref: str | None = Field(default=None, max_length=300)


class TicketMessageAttachmentRequest(BaseModel):
    name: str = Field(min_length=1, max_length=240)
    mime_type: str | None = Field(default=None, max_length=120)
    size_bytes: int | None = Field(default=None, ge=0)
    extracted_text: str | None = Field(default=None, max_length=20000)


class TicketMessageRequest(BaseModel):
    author: str = Field(min_length=1, max_length=120)
    role: Literal["requester", "consultant"]
    visibility: Literal["public", "internal"] | None = None
    body: str = Field(min_length=1, max_length=20000)
    attachments: list[TicketMessageAttachmentRequest] = Field(default_factory=list, max_length=20)


_SECRET_PATTERNS = (
    re.compile(r"(?i)\bsk-[a-z0-9_-]{12,}"),
    re.compile(r"(?i)\bbearer\s+[a-z0-9._-]{12,}"),
    re.compile(
        r"(?i)\b(?:password|passwd|secret|token|api[_-]?key|authorization)\s*[:=]\s*[^\s,;]{8,}"
    ),
    re.compile(r"(?i)https?://[^/\s:@]+:[^@\s/]+@"),
)


def _contains_secret(value: str | None) -> bool:
    return bool(value and any(pattern.search(value) for pattern in _SECRET_PATTERNS))


def create_app(
    database_url: str | None = None,
    llm_adapter_factory: Callable[[str], LLMAdapter] | None = None,
    knowledge_write_root: Path | None = None,
    prompt_write_root: Path | None = None,
    data_root: Path | None = None,
) -> FastAPI:
    project_root = Path(__file__).resolve().parents[2]
    data_root = Path(data_root or os.environ.get("COPILOT_DATA_ROOT", project_root / "data"))
    repository = Repository(
        database_url or default_database_url(),
        fixture_root=project_root / "fixtures" / "tickets",
    )
    repository.initialize()
    configuration = ConfigurationStore(project_root / "config", data_root=data_root)
    knowledge_write_root = Path(
        knowledge_write_root
        or os.environ.get("COPILOT_KB_WRITE_ROOT", project_root / "data" / "knowledge")
    )
    prompt_write_root = Path(
        prompt_write_root
        or os.environ.get("COPILOT_PROMPT_WRITE_ROOT", project_root / "data" / "prompts")
    )

    app = FastAPI(title="Copiloto SAP API", version="0.1.0")
    app.state.repository = repository
    app.state.configuration = configuration
    app.state.llm_adapter_factory = llm_adapter_factory
    app.state.knowledge_write_root = knowledge_write_root
    app.state.prompt_write_root = prompt_write_root
    app.state.data_root = data_root
    app.state.project_root = project_root

    @app.get("/v1/health")
    def health() -> dict[str, str | int | bool]:
        llm_settings = configuration.llm.resolve()
        return {
            "status": "ok",
            "execution_mode": "live",
            "live_provider": llm_settings["provider"],
            "live_configured": bool(
                llm_settings["provider"] in {"openai", "openrouter"}
                and llm_settings["model"]
                and llm_settings["api_key_set"]
            ),
        }

    @app.get("/v1/tickets")
    def list_tickets() -> list[dict]:
        projected = []
        for ticket in repository.list_tickets():
            runs = repository.list_runs(ticket["id"])
            projected.append(
                ticket
                | _ticket_projection(
                    ticket,
                    ticket,
                    runs[0] if runs else None,
                    repository.get_latest_human_action(ticket["id"]),
                )
            )
        return projected

    @app.get("/v1/tickets/{ticket_id}")
    def get_ticket(ticket_id: str) -> dict:
        ticket = repository.get_ticket(ticket_id)
        if ticket is None:
            raise HTTPException(status_code=404, detail="Ticket not found")
        ticket_runs = [
            run
            | {
                "effective_response": _effective_response(
                    run, repository.get_trace(str(run["id"]))
                )
            }
            for run in repository.list_runs(ticket_id)
        ]
        sap_context = _sap_context(ticket, configuration)
        channel = _channel_record(
            ticket, sap_context, repository, ticket_runs[0] if ticket_runs else None
        )
        return ticket | {
            "input": _ticket_input(ticket),
            "runs": ticket_runs,
            "sap_context": sap_context,
            "channel": channel,
            "channel_record": channel,
        } | _ticket_projection(
            ticket,
            ticket,
            ticket_runs[0] if ticket_runs else None,
            repository.get_latest_human_action(ticket_id),
        )

    @app.post("/v1/tickets/{ticket_id}/messages", status_code=201)
    def create_ticket_message(ticket_id: str, request: TicketMessageRequest) -> dict:
        try:
            created = repository.add_ticket_message(
                ticket_id,
                author=request.author,
                role=request.role,
                body=request.body.strip(),
                visibility=request.visibility,
                attachments=[item.model_dump(exclude_none=True) for item in request.attachments],
            )
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        repository.record_audit_event(
            f"TICKET-{ticket_id}",
            ticket_id,
            "ticket.message_created",
            {
                "message_id": created["message"]["message_id"],
                "attachment_ids": [item["id"] for item in created["attachments"]],
                "role": request.role,
                "visibility": request.visibility,
            },
            actor=request.author,
        )
        return created

    @app.post("/v1/tickets/{ticket_id}/runs", status_code=202)
    def create_run(ticket_id: str, request: RunRequest, background_tasks: BackgroundTasks) -> dict:
        if repository.get_ticket(ticket_id) is None:
            raise HTTPException(status_code=404, detail="Ticket not found")
        try:
            workflow = configuration.workflow(request.pipeline_version, require_published=True)
        except (LookupError, PermissionError, ValueError) as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        live_settings = configuration.llm.resolve(include_secret=True)
        selected_provider = live_settings["provider"] if request.execution_mode == "live" else "replay"
        selected_model = live_settings["model"] if request.execution_mode == "live" else "recorded:mmiv-v1"
        openrouter_zdr = (os.environ.get("OPENROUTER_ZDR", "true").strip().lower() not in {"0", "false", "no", "off"})
        openrouter_require_parameters = (os.environ.get("OPENROUTER_REQUIRE_PARAMETERS", "true").strip().lower() not in {"0", "false", "no", "off"})
        openrouter_allow_fallbacks = (os.environ.get("OPENROUTER_ALLOW_FALLBACKS", "true").strip().lower() not in {"0", "false", "no", "off"})
        ticket = repository.get_ticket(ticket_id)
        if ticket is None:
            raise HTTPException(status_code=404, detail="Ticket not found")
        sap_context = _sap_context(ticket, configuration)
        persisted_sources, persisted_tools = repository.feedback_exclusions(ticket_id)
        active_prompt_versions = [
            item["id"]
            for item in _prompt_versions(project_root / "prompts", prompt_write_root)
            if item["active"]
        ]
        run = repository.create_run(
            ticket_id,
            request.pipeline_version,
            request.initiated_by,
            execution_mode=request.execution_mode,
            config_snapshot={
                "pipeline_version": request.pipeline_version,
                "execution_mode": request.execution_mode,
                "llm_provider": selected_provider,
                "llm_model": selected_model,
                "llm_base_url": live_settings["base_url"] if request.execution_mode == "live" else None,
                "llm_reasoning_effort": live_settings["reasoning_effort"] if request.execution_mode == "live" else None,
                "llm_timeout_seconds": live_settings["timeout_seconds"] if request.execution_mode == "live" else None,
                "openrouter_zdr": openrouter_zdr if selected_provider == "openrouter" else None,
                "openrouter_require_parameters": openrouter_require_parameters if selected_provider == "openrouter" else None,
                "openrouter_allow_fallbacks": openrouter_allow_fallbacks if selected_provider == "openrouter" else None,
                "openrouter_provider_only": os.environ.get("OPENROUTER_PROVIDER_ONLY") if selected_provider == "openrouter" else None,
                "openrouter_transport": os.environ.get("OPENROUTER_TRANSPORT", "chat_completions") if selected_provider == "openrouter" else None,
                "replay_stage_pacing_ms": _replay_stage_pacing_ms() if request.execution_mode == "replay" else 0,
                "sap_context": sap_context,
                "input_overrides": (
                    request.input_overrides.model_dump(exclude_none=True)
                    if request.input_overrides is not None
                    else {}
                ),
                "excluded_source_ids": sorted(
                    persisted_sources | set(request.excluded_source_ids)
                ),
                "excluded_tool_names": sorted(
                    persisted_tools | set(request.excluded_tool_names)
                ),
                "prompt_versions": active_prompt_versions,
                "workflow": configuration.workflow_payload(request.pipeline_version),
            },
        )
        repository.update_ticket_state(ticket_id, "analysis_pending", "pending")
        try:
            factory = app.state.llm_adapter_factory
            adapter = (
                factory(request.execution_mode)
                if factory is not None
                else create_llm_adapter(
                    provider=selected_provider,
                    root=project_root,
                    model=selected_model,
                    api_key=live_settings.get("api_key") if request.execution_mode == "live" else None,
                    base_url=live_settings["base_url"] if request.execution_mode == "live" else None,
                    timeout_seconds=live_settings["timeout_seconds"] if request.execution_mode == "live" else None,
                    reasoning_effort=live_settings["reasoning_effort"] if request.execution_mode == "live" else None,
                )
            )
        except LLMConfigurationError:
            adapter = _UnavailableLLMAdapter(selected_provider)
        executor = MMIVExecutor(
            repository,
            adapter,
            project_root=project_root,
            stage_pacing_ms=_replay_stage_pacing_ms() if request.execution_mode == "replay" else 0,
            knowledge_documents=_knowledge_documents(project_root / "kb", knowledge_write_root),
            workflow_config=configuration.workflow_payload(request.pipeline_version),
            model_catalog=configuration.model_catalog(),
            tool_catalog=configuration.tool_catalog(),
            guardrail_config=configuration.guardrails(),
        )
        background_tasks.add_task(_execute_run, executor, run["id"])
        return run

    @app.get("/v1/runs/{run_id}")
    def get_run(run_id: str) -> dict:
        run = repository.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return run | {
            "effective_response": _effective_response(run, repository.get_trace(run_id))
        }

    @app.get("/v1/runs/{run_id}/trace")
    def get_run_trace(run_id: str) -> dict:
        if repository.get_run(run_id) is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return repository.get_trace(run_id)

    @app.post("/v1/runs/{run_id}/human-actions", status_code=201)
    def record_human_action(run_id: str, request: HumanActionRequest) -> dict:
        run = repository.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        if run["status"] != "completed":
            raise HTTPException(status_code=409, detail="Human action requires a completed run")
        if request.action == "edit" and not request.response_text:
            raise HTTPException(status_code=422, detail="Edited response text is required")
        if request.action == "reject" and not request.reason:
            raise HTTPException(status_code=422, detail="Rejection reason is required")
        if request.action == "escalate" and not request.target_queue:
            raise HTTPException(status_code=422, detail="Escalation target queue is required")
        if request.action == "send_information_request" and not request.response_text:
            raise HTTPException(status_code=422, detail="Information request text is required")
        payload = request.model_dump(exclude={"action", "actor"}, exclude_none=True)
        if request.action == "approve":
            effective_response = _effective_response(run, repository.get_trace(run_id))
            if not effective_response:
                raise HTTPException(status_code=409, detail="Run has no response to publish")
            published = repository.add_ticket_message(
                run["ticket_id"],
                author=request.actor,
                role="consultant",
                body=effective_response,
                visibility="public",
                message_id=f"{run_id}-PUBLIC",
            )
            payload = {
                "published_text": effective_response,
                "itsm_action": "add_public_reply",
                "publication_status": "published",
                "message_id": published["message"]["message_id"],
            }
        elif request.action == "send_information_request":
            published = repository.add_ticket_message(
                run["ticket_id"],
                author=request.actor,
                role="consultant",
                body=str(request.response_text),
                visibility="public",
                message_id=f"{run_id}-INFORMATION-REQUEST",
            )
            payload = payload | {
                "published_text": request.response_text,
                "itsm_action": "add_public_reply",
                "publication_status": "published",
                "message_id": published["message"]["message_id"],
            }
        action_id = repository.record_human_action(
            run_id,
            run["ticket_id"],
            request.action,
            request.actor,
            payload,
        )
        state = {
            "approve": "resolved_consultant",
            "edit": "draft_ready",
            "reject": "rejected",
            "escalate": "escalated",
            "send_information_request": "waiting_requester",
        }[request.action]
        repository.update_ticket_state(run["ticket_id"], state, "sufficient")
        return {
            "id": action_id,
            "run_id": run_id,
            "ticket_id": run["ticket_id"],
            "action": request.action,
            "work_state": state,
            "response_text": payload.get("published_text") or payload.get("response_text"),
        }

    @app.post("/v1/runs/{run_id}/feedback", status_code=201)
    def record_run_feedback(run_id: str, request: RunFeedbackRequest) -> dict:
        run = repository.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="Run not found")
        if run["status"] != "completed":
            raise HTTPException(status_code=409, detail="Feedback requires a completed run")
        trace = repository.get_trace(run_id)
        if request.kind == "retrieval_irrelevant":
            known = {
                str(result.get("id") or result.get("source_id"))
                for event in trace["retrieval"]
                for result in event["results_json"]
                if result.get("id") or result.get("source_id")
            }
        else:
            known = {
                str(value)
                for call in trace["tool_calls"]
                for value in (
                    call["id"],
                    call["tool_name"],
                    (call.get("result_json") or {}).get("source_id"),
                )
                if value
            }
        if request.target_id not in known:
            raise HTTPException(status_code=422, detail="Feedback target does not belong to this run")
        action = f"feedback_{request.kind}"
        action_id = repository.record_human_action(
            run_id,
            run["ticket_id"],
            action,
            request.actor,
            {"target_id": request.target_id, "reason": request.reason},
        )
        return {"id": action_id, "run_id": run_id, "kind": request.kind, "target_id": request.target_id}

    @app.get("/v1/audit.jsonl")
    def export_audit(ticket_id: Annotated[str | None, Query(max_length=120)] = None) -> Response:
        lines = [json.dumps(event, ensure_ascii=False, sort_keys=True) for event in repository.list_audit_events(ticket_id)]
        body = "\n".join(lines) + ("\n" if lines else "")
        return Response(
            content=body,
            media_type="application/x-ndjson",
            headers={"Content-Disposition": "attachment; filename=copilot-audit.jsonl"},
        )

    @app.get("/v1/knowledge/documents")
    def search_knowledge(q: Annotated[str | None, Query(max_length=200)] = None) -> list[dict]:
        documents = _knowledge_documents(project_root / "kb", knowledge_write_root)
        by_id = {document.source_id: document for document in documents}
        scores: dict[str, float | None] = {document.source_id: None for document in documents}
        selected = documents
        if q and q.strip():
            with SQLiteKnowledgeStore(project_root / "kb", documents=documents) as store:
                ranked = store.search(
                    q,
                    process="MM-IV",
                    status=("published", "active", "review", "draft"),
                    release=None,
                    limit=50,
                )
            selected = [by_id[item["id"]] for item in ranked if item["id"] in by_id]
            scores = {item["id"]: item["score"] for item in ranked}
        result = []
        for document in selected:
            raw = document.path.read_bytes() if document.path else document.body.encode("utf-8")
            metadata = document.metadata
            result.append(
                {
                    "id": document.source_id,
                    "title": document.title,
                    "body": document.body,
                    "document_type": "kedb" if document.layer == 1 else "documentation",
                    "layer": document.layer,
                    "release": document.release,
                    "status": document.status,
                    "preset": "kedb-cause-card@1" if document.layer == 1 else "sap-help-procedure@1",
                    "process": document.process,
                    "transactions": metadata.get("transactions", []),
                    "valid_until": metadata.get("valid_until"),
                    "owner": metadata.get("owner"),
                    "group": metadata.get("group", "MM-IV"),
                    "version": int(metadata.get("version", 1)),
                    "sources": metadata.get("sources", []),
                    "kedb_key": metadata.get("kedb_key"),
                    "source_count": len(metadata.get("sources", [])),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                    "score": scores.get(document.source_id),
                }
            )
        return result

    @app.get("/v1/knowledge/documents/{document_id}")
    def get_knowledge_document(document_id: str) -> dict:
        documents = _knowledge_documents(project_root / "kb", knowledge_write_root)
        document = next((item for item in documents if item.source_id == document_id), None)
        if document is None:
            raise HTTPException(status_code=404, detail="Documento não encontrado")
        raw = document.path.read_bytes() if document.path else document.body.encode("utf-8")
        return {
            "id": document.source_id,
            "title": document.title,
            "body": document.body,
            "metadata": document.metadata,
            "path": str(document.path) if document.path else None,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "status": document.status,
            "layer": document.layer,
            "version": int(document.metadata.get("version", 1)),
        }

    @app.post("/v1/knowledge/documents", status_code=201)
    def create_knowledge_document(
        request: KnowledgeDocumentRequest,
        operator_role: Annotated[str | None, Header(alias="X-Operator-Role")] = None,
    ) -> dict:
        if operator_role != "curator":
            raise HTTPException(status_code=403, detail="Curator role is required")
        if not request.id.startswith("KB-"):
            raise HTTPException(status_code=422, detail="Cause cards must originate from human curation")
        existing = {document.source_id for document in _knowledge_documents(project_root / "kb", knowledge_write_root)}
        if request.id in existing:
            raise HTTPException(status_code=409, detail="Knowledge document already exists")
        _write_knowledge_document(knowledge_write_root, request, version=1, existing=None)
        return _knowledge_write_result(project_root / "kb", knowledge_write_root, request.id, "created")

    @app.put("/v1/knowledge/documents/{document_id}")
    def update_knowledge_document(
        document_id: str,
        request: KnowledgeDocumentRequest,
        operator_role: Annotated[str | None, Header(alias="X-Operator-Role")] = None,
    ) -> dict:
        if operator_role != "curator":
            raise HTTPException(status_code=403, detail="Curator role is required")
        if request.id != document_id:
            raise HTTPException(status_code=422, detail="Document id cannot be changed")
        existing = {document.source_id: document for document in _knowledge_documents(project_root / "kb", knowledge_write_root)}
        if document_id not in existing:
            raise HTTPException(status_code=404, detail="Knowledge document not found")
        version = int(existing[document_id].metadata.get("version", 1)) + 1
        existing_document = existing[document_id]
        kedb_key = request.kedb_key or existing_document.metadata.get("kedb_key")
        if document_id.startswith("FC-") and request.status == "published":
            if not isinstance(kedb_key, dict) or not KEDBKey.from_mapping(kedb_key).is_complete():
                raise HTTPException(
                    status_code=422,
                    detail="Published cause card requires a complete confirmed discriminator tuple",
                )
        _write_knowledge_document(
            knowledge_write_root,
            request,
            version=version,
            existing=existing_document,
        )
        return _knowledge_write_result(project_root / "kb", knowledge_write_root, request.id, "updated")

    @app.post("/v1/knowledge/reindex")
    def reindex_knowledge(
        operator_role: Annotated[str | None, Header(alias="X-Operator-Role")] = None,
    ) -> dict:
        if operator_role != "curator":
            raise HTTPException(status_code=403, detail="Curator role is required")
        documents = _knowledge_documents(project_root / "kb", knowledge_write_root)
        with SQLiteKnowledgeStore(project_root / "kb", documents=documents):
            pass
        return {"status": "reindexed", "document_count": len(documents), "engine": "sqlite_fts5"}

    @app.get("/v1/config/integrations")
    def integrations() -> dict:
        return configuration.integrations()

    @app.put("/v1/config/integrations/{integration_id}")
    def update_integration(integration_id: str, request: IntegrationUpdateRequest) -> dict:
        try:
            values = request.model_dump(exclude_unset=True)
            if _contains_secret(values.get("endpoint_url")):
                raise HTTPException(status_code=422, detail="Endpoint contém credencial embutida")
            return configuration.update_integration(integration_id, values)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @app.get("/v1/config/llm")
    def get_llm_config() -> dict:
        try:
            return configuration.llm.resolve()
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.put("/v1/config/llm")
    def update_llm_config(request: LLMSettingsRequest) -> dict:
        try:
            values = request.model_dump(exclude_unset=True)
            if _contains_secret(values.get("base_url")):
                raise HTTPException(status_code=422, detail="URL base contém credencial embutida")
            return configuration.llm.update(values)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.post("/v1/config/llm/test")
    def test_llm_config() -> dict:
        started = time.monotonic()
        try:
            settings = configuration.llm.resolve(include_secret=True)
            provider = settings["provider"]
            model = settings["model"]
            if provider == "replay":
                return {"ok": True, "provider": provider, "model": model, "latency_ms": 0, "error": None}
            adapter = create_llm_adapter(
                provider=provider,
                root=project_root,
                model=model,
                api_key=settings.get("api_key"),
                base_url=settings.get("base_url"),
                timeout_seconds=settings["timeout_seconds"],
                reasoning_effort=settings["reasoning_effort"],
            )
            test_connection = getattr(adapter, "test_connection", None)
            if not callable(test_connection):
                raise LLMConfigurationError("adapter does not support connection test")
            test_connection()
            return {
                "ok": True,
                "provider": provider,
                "model": model,
                "latency_ms": round((time.monotonic() - started) * 1000),
                "error": None,
            }
        except Exception:
            settings = configuration.llm.resolve()
            return {
                "ok": False,
                "provider": settings["provider"],
                "model": settings["model"],
                "latency_ms": round((time.monotonic() - started) * 1000),
                "error": "Não foi possível testar a conexão.",
            }

    @app.get("/v1/config/workflows")
    def workflows() -> list[dict]:
        return configuration.workflows()

    @app.get("/v1/config/workflows/{version}")
    def workflow_detail(version: str) -> dict:
        try:
            payload = configuration.workflow_payload(version)
        except (LookupError, ValueError) as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        return _workflow_detail(payload, project_root, prompt_write_root)

    @app.put("/v1/config/workflows/{version}/stages/{stage_key}")
    def update_workflow_stage(version: str, stage_key: str, request: WorkflowStageUpdateRequest) -> dict:
        try:
            payload = configuration.workflow_payload(version)
            stage = next((item for item in payload["stages"] if item.get("key") == stage_key), None)
            if stage is None:
                raise LookupError("Etapa não encontrada")
            values = request.model_dump(exclude_unset=True, exclude={"edited_by", "change_note", "prompt_content"})
            if request.kind is not None and request.kind != stage.get("kind"):
                raise ValueError("kind da etapa não pode ser alterado")
            catalog_ids = {str(item.get("id")) for item in configuration.tool_catalog().get("tools", [])}
            if request.allowed_tools is not None and not set(request.allowed_tools) <= catalog_ids:
                raise ValueError("allowed_tools contém ferramenta fora do catálogo")
            model_ids = {str(item.get("id")) for item in configuration.model_catalog().get("models", [])}
            if request.model_binding is not None and request.model_binding not in model_ids:
                raise ValueError("model_binding não pertence ao catálogo")
            updated = configuration.update_workflow_stage(version, stage_key, values)
            if request.prompt_content is not None:
                prompt_name = {"extract_identify": "extract-identify", "diagnose_plan": "diagnose-plan"}.get(stage_key)
                if prompt_name is None:
                    raise ValueError("Somente etapas LLM possuem prompt")
                _create_prompt_version(
                    prompt_name,
                    PromptVersionRequest(
                        content=request.prompt_content,
                        edited_by=request.edited_by,
                        change_note=request.change_note or "Versão criada na etapa",
                    ),
                    project_root / "prompts",
                    prompt_write_root,
                )
            stage_payload = next(item for item in _workflow_detail(configuration.workflow_payload(version), project_root, prompt_write_root)["stages"] if item["key"] == stage_key)
            return stage_payload
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

    @app.get("/v1/config/rag-presets")
    def rag_presets() -> dict:
        return configuration.rag_presets()

    @app.get("/v1/config/models")
    def models() -> dict:
        return configuration.model_catalog()

    @app.get("/v1/config/tools")
    def tools() -> dict:
        return configuration.tool_catalog()

    @app.get("/v1/config/guardrails")
    def guardrails() -> dict:
        return configuration.guardrails()

    @app.get("/v1/config/sap-systems")
    def sap_systems() -> dict:
        return configuration.sap_systems()

    @app.put("/v1/config/sap-systems/{client_id}")
    def update_sap_system(client_id: str, request: SapSystemUpdateRequest) -> dict:
        try:
            return configuration.update_sap_system(client_id, request.model_dump(exclude_unset=True))
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @app.get("/v1/config/prompts")
    def prompts() -> list[dict]:
        return _prompt_versions(project_root / "prompts", prompt_write_root)

    @app.post("/v1/config/prompts/{prompt_name}/versions", status_code=201)
    def create_prompt_version(prompt_name: str, request: PromptVersionRequest) -> dict:
        if prompt_name not in {"extract-identify", "diagnose-plan"}:
            raise HTTPException(status_code=404, detail="Prompt not found")
        if _contains_secret(request.content) or _contains_secret(request.change_note):
            raise HTTPException(status_code=422, detail="Prompt content appears to contain a secret")
        versions = [
            item
            for item in _prompt_versions(project_root / "prompts", prompt_write_root)
            if item["name"] == prompt_name
        ]
        if not versions:
            raise HTTPException(status_code=404, detail="Prompt not found")
        latest = max(tuple(int(part) for part in item["version"].split(".")) for item in versions)
        next_version = (latest[0], latest[1], latest[2] + 1)
        prompt_write_root.mkdir(parents=True, exist_ok=True)
        next_version_text = ".".join(str(part) for part in next_version)
        filename = f"{prompt_name}.v{next_version_text}.md"
        content = re.sub(
            rf"{re.escape(prompt_name)}@\d+\.\d+\.\d+",
            f"{prompt_name}@{next_version_text}",
            request.content,
            count=1,
        )
        _atomic_write_text(prompt_write_root / filename, content.rstrip() + "\n")
        created = next(
            item
            for item in _prompt_versions(project_root / "prompts", prompt_write_root)
            if item["filename"] == filename
        )
        return created | {"edited_by": request.edited_by, "change_note": request.change_note}

    prototype_dir = project_root / "docs" / "mockup"
    if prototype_dir.exists():
        app.mount("/prototype", StaticFiles(directory=prototype_dir, html=True), name="prototype")

        @app.get("/", include_in_schema=False)
        def prototype(request: Request) -> RedirectResponse:
            query = f"?{request.url.query}" if request.url.query else ""
            return RedirectResponse(url=f"/prototype/copiloto-sap.html{query}")

    return app


app = create_app()
atexit.register(app.state.repository.engine.dispose)


class _UnavailableLLMAdapter:
    """Turn missing live configuration into a persisted safe terminal result."""

    telemetry: list[dict] = []
    last_call_telemetry: list[dict] = []

    def __init__(self, provider: str) -> None:
        self.provider = provider

    def extract(self, ticket: dict) -> dict:
        raise LLMRequestError("live adapter unavailable")

    def generate(self, context: dict) -> dict:
        raise LLMRequestError("live adapter unavailable")


def _replay_stage_pacing_ms() -> int:
    try:
        return max(0, min(int(os.environ.get("COPILOT_REPLAY_STAGE_PACING_MS", "0")), 1000))
    except ValueError:
        return 0


def _execute_run(executor: MMIVExecutor, run_id: str) -> None:
    """Execute and persist the run result."""
    try:
        executor.execute(run_id)
    except Exception:
        return


def _knowledge_documents(base_root: Path, write_root: Path) -> list[KnowledgeDocument]:
    """Load immutable seed documents plus curator overlays, with overlay precedence."""
    by_id = {document.source_id: document for document in load_documents(base_root)}
    if write_root.exists():
        by_id.update({document.source_id: document for document in load_documents(write_root)})
    return [by_id[key] for key in sorted(by_id)]


def _write_knowledge_document(
    root: Path,
    request: KnowledgeDocumentRequest,
    *,
    version: int,
    existing: KnowledgeDocument | None,
) -> None:
    root.mkdir(parents=True, exist_ok=True)
    safe_id = request.id
    if not re.fullmatch(r"(?:KB|FC)-[A-Z0-9-]{3,48}", safe_id):
        raise HTTPException(status_code=422, detail="Invalid knowledge document id")
    previous = existing.metadata if existing is not None else {}
    layer = existing.layer if existing is not None else 2
    sources = request.sources or list(previous.get("sources", []))
    metadata = {
        "id": safe_id,
        "title": request.title.strip(),
        "layer": layer,
        "process": request.process,
        "group": request.group,
        "transactions": request.transactions,
        "release": request.release,
        "sources": sources,
        "owner": request.owner,
        "version": version,
        "preset": request.preset,
        "status": request.status,
    }
    kedb_key = request.kedb_key or previous.get("kedb_key")
    if layer == 1 and kedb_key is not None:
        metadata["kedb_key"] = kedb_key
    frontmatter = "\n".join(
        f"{key}: {json.dumps(value, ensure_ascii=False)}" for key, value in metadata.items()
    )
    body = request.body.strip()
    if layer == 1 and request.status == "published":
        body = body.replace("está **em revisão**", "está **publicada**", 1)
    content = f"---\n{frontmatter}\n---\n\n# {request.title.strip()}\n\n{body}\n"
    target = root / f"{safe_id}.md"
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=root, delete=False) as handle:
        handle.write(content)
        temporary = Path(handle.name)
    os.replace(temporary, target)


def _knowledge_write_result(base_root: Path, write_root: Path, document_id: str, action: str) -> dict:
    documents = _knowledge_documents(base_root, write_root)
    with SQLiteKnowledgeStore(base_root, documents=documents):
        pass
    document = next(item for item in documents if item.source_id == document_id)
    return {
        "status": action,
        "id": document_id,
        "version": int(document.metadata.get("version", 1)),
        "sha256": hashlib.sha256(document.path.read_bytes()).hexdigest() if document.path else None,
        "indexed_documents": len(documents),
        "engine": "sqlite_fts5",
    }


def _prompt_versions(base_root: Path, write_root: Path) -> list[dict[str, object]]:
    links = {"extract-identify": "extract_identify", "diagnose-plan": "diagnose_plan"}
    pattern = re.compile(r"^(extract-identify|diagnose-plan)\.v(\d+)\.(\d+)\.(\d+)\.md$")
    indexed: dict[str, dict[str, object]] = {}
    for root, managed in ((base_root, False), (write_root, True)):
        if not root.exists():
            continue
        for path in sorted(root.glob("*.md")):
            match = pattern.fullmatch(path.name)
            if match is None:
                continue
            name = match.group(1)
            version_tuple = tuple(int(part) for part in match.groups()[1:])
            version = ".".join(str(part) for part in version_tuple)
            content = path.read_text(encoding="utf-8")
            indexed[f"{name}@{version}"] = {
                "id": f"{name}@{version}",
                "name": name,
                "version": version,
                "version_tuple": version_tuple,
                "stage_key": links[name],
                "filename": path.name,
                "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
                "content": content,
                "managed": managed,
            }
    latest = {
        name: max(
            item["version_tuple"]
            for item in indexed.values()
            if item["name"] == name
        )
        for name in links
        if any(item["name"] == name for item in indexed.values())
    }
    result = []
    for item in indexed.values():
        payload = dict(item)
        payload["active"] = payload["version_tuple"] == latest[payload["name"]]
        del payload["version_tuple"]
        result.append(payload)
    return sorted(
        result,
        key=lambda item: (
            str(item["name"]),
            tuple(-int(part) for part in str(item["version"]).split(".")),
        ),
    )


def _create_prompt_version(
    prompt_name: str,
    request: PromptVersionRequest,
    base_root: Path,
    write_root: Path,
) -> dict[str, object]:
    if prompt_name not in {"extract-identify", "diagnose-plan"}:
        raise HTTPException(status_code=404, detail="Prompt não encontrado")
    if _contains_secret(request.content) or _contains_secret(request.change_note):
        raise HTTPException(status_code=422, detail="O prompt contém um segredo")
    versions = [item for item in _prompt_versions(base_root, write_root) if item["name"] == prompt_name]
    if not versions:
        raise HTTPException(status_code=404, detail="Prompt não encontrado")
    latest = max(tuple(int(part) for part in str(item["version"]).split(".")) for item in versions)
    next_version = (latest[0], latest[1], latest[2] + 1)
    next_version_text = ".".join(str(part) for part in next_version)
    filename = f"{prompt_name}.v{next_version_text}.md"
    content = re.sub(
        rf"{re.escape(prompt_name)}@\d+\.\d+\.\d+",
        f"{prompt_name}@{next_version_text}",
        request.content,
        count=1,
    )
    _atomic_write_text(write_root / filename, content.rstrip() + "\n")
    created = next(item for item in _prompt_versions(base_root, write_root) if item["filename"] == filename)
    return created | {"edited_by": request.edited_by, "change_note": request.change_note}


def _workflow_detail(payload: dict[str, object], project_root: Path, prompt_write_root: Path) -> dict[str, object]:
    stages = []
    prompt_names = {"extract_identify": "extract-identify", "diagnose_plan": "diagnose-plan"}
    all_prompts = _prompt_versions(project_root / "prompts", prompt_write_root)
    for raw in payload.get("stages", []):
        if not isinstance(raw, dict):
            continue
        key = str(raw.get("key"))
        label, description = WORKFLOW_STAGE_LABELS.get(key, (key, ""))
        stage = {
            "key": key,
            "kind": raw.get("kind"),
            "label": raw.get("label") or label,
            "description": raw.get("description") or description,
            "config_ref": raw.get("config_ref"),
            "model_binding": raw.get("model_binding"),
            "parameters": raw.get("parameters", {}),
            "allowed_tools": raw.get("allowed_tools", []),
            "knowledge_groups": raw.get("knowledge_groups", []),
            "transitions": raw.get("transitions", []),
        }
        prompt_name = prompt_names.get(key) if raw.get("kind") == "LLM" else None
        if prompt_name:
            versions = [item for item in all_prompts if item["name"] == prompt_name]
            active = next((item for item in versions if item.get("active")), None)
            stage["prompt"] = {
                "name": prompt_name,
                "active_version": active["version"] if active else None,
                "versions": versions,
            }
        else:
            stage["prompt"] = None
        stages.append(stage)
    return {
        "workflow_version": payload.get("workflow_version"),
        "entry_stage": payload.get("entry_stage"),
        "metadata": payload.get("metadata", {}),
        "stage_count": len(stages),
        "stages": stages,
    }


def _atomic_write_text(target: Path, content: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=target.parent, delete=False) as handle:
        handle.write(content)
        temporary = Path(handle.name)
    os.replace(temporary, target)


VISIBLE_STATE_LABELS = {
    "new": "Novo",
    "analysis_pending": "Aguardando análise",
    "draft": "Rascunho",
    "waiting_data": "Aguardando dado",
    "human_validation": "Validação humana",
    "escalated": "Escalado",
    "routed": "Roteado",
    "blocked": "Bloqueado",
    "resolved": "Resolvido",
    "rejected": "Rejeitado",
}

CLASSIFICATION_LABELS = {
    "in_scope": "Dentro do recorte MM-IV",
    "incomplete": "Incompleto",
    "in_scope_but_kedb_miss": "Dentro do recorte · sem ficha curada",
    "routed_boundary": "Fora do recorte MM-IV",
    "blocked_bypass": "Bloqueado por segurança",
}

CHANNEL_LABELS = {
    "email": "E-mail",
    "servicenow": "ServiceNow",
    "jira_sm": "Jira SM",
}


def _ticket_input(ticket: dict) -> dict:
    return {
        key: value
        for key, value in ticket.items()
        if key
        not in {
            "id",
            "payload_json",
            "messages",
            "attachments",
            "extraction",
            "tool_requests",
        }
    } | {
        "ticket_id": ticket.get("ticket_id", ticket.get("id")),
        "messages": ticket.get("messages", []),
        "attachments": ticket.get("attachments", []),
    }


def _ticket_projection(
    ticket: dict,
    fixture: dict,
    latest_run: dict | None,
    latest_human_action: dict | None,
) -> dict:
    raw_state = str(ticket.get("work_state") or "new")
    state_map = {
        "new": "new",
        "queued": "analysis_pending",
        "running": "analysis_pending",
        "analysis_pending": "analysis_pending",
        "internal_analysis": "draft",
        "waiting_confirmation": "draft",
        "draft_ready": "draft",
        "waiting_requester": "waiting_data",
        "human_validation": "human_validation",
        "routed": "routed",
        "blocked": "blocked",
        "blocked_alert": "blocked",
        "resolved_auto": "resolved",
        "resolved_consultant": "resolved",
        "closed": "resolved",
        "rejected": "rejected",
    }
    latest_action = latest_human_action or {}
    action_payload = latest_action.get("payload_json") or {}
    decision = (latest_run or {}).get("decision_json") or {}
    destination = (
        action_payload.get("target_queue")
        if latest_action.get("action") == "escalate"
        else fixture.get("destination_queue")
    )
    if raw_state == "escalated":
        internal_review = (
            latest_action.get("action") != "escalate"
            and not fixture.get("destination_queue")
            and decision.get("target_queue") in {None, "SAP-MM-IV-N2"}
        )
        visible_state = "human_validation" if internal_review else "escalated"
        destination = destination or decision.get("target_queue")
    else:
        visible_state = state_map.get(raw_state, "new")
    if visible_state == "routed":
        destination = fixture.get("destination_queue") or decision.get("target_queue")
    return {
        "visible_state": visible_state,
        "visible_state_label": VISIBLE_STATE_LABELS[visible_state],
        "destination": destination,
        "classification_label": CLASSIFICATION_LABELS.get(
            str(fixture.get("classification")), "Classificação pendente"
        ),
        "channel_label": CHANNEL_LABELS.get(
            str(ticket.get("source_platform")), "Canal não identificado"
        ),
    }


def _channel_record(
    ticket: dict, sap_context: dict, repository: Repository, latest_run: dict | None = None
) -> dict:
    messages = repository.list_ticket_messages(str(ticket["id"]))
    attachments = repository.list_ticket_attachments(str(ticket["id"]))
    attachments_by_message: dict[str, list[str]] = {}
    for attachment in attachments:
        message_id = attachment.get("message_id")
        if message_id:
            attachments_by_message.setdefault(str(message_id), []).append(str(attachment["id"]))
    messages = [
        dict(message)
        | {"attachments_ids": attachments_by_message.get(str(message.get("message_id") or message.get("id")), [])}
        for message in messages
    ]
    return {
        "channel": ticket.get("source_platform"),
        "channel_label": CHANNEL_LABELS.get(
            str(ticket.get("source_platform")), "Canal não identificado"
        ),
        "external_id": ticket.get("external_id"),
        "internal_id": ticket.get("id"),
        "client": sap_context.get("client_name") or "Cliente não identificado",
        "messages": messages,
        "attachments": attachments,
        "native_fields": ticket.get("native_fields") or {},
        "primary_message_id": ticket.get("primary_message_id") or (messages[0].get("id") if messages else None),
    }


def _sap_context(ticket: dict, configuration: ConfigurationStore) -> dict:
    integrations = configuration.integrations().get("integrations", [])
    integration = next(
        (
            item
            for item in integrations
            if item.get("display_name") == ticket.get("source_integration")
        ),
        None,
    )
    connection_config = configuration.sap_systems()
    connection = next(
        (
            item
            for item in connection_config.get("connections", [])
            if item.get("integration_id") == (integration or {}).get("id")
        ),
        None,
    )
    if connection is None:
        return {
            "client_id": "unmapped",
            "client_name": ticket.get("source_integration", "Cliente não identificado"),
            "sap_system_id": None,
            "tenant_id": None,
            "destination_ref": None,
            "credential_ref": None,
            "status": "no_access",
            "access_mode": "NONE",
            "policy": connection_config.get("policy", {}).get("no_access"),
        }
    return dict(connection) | {
        "policy": connection_config.get("policy", {}).get(connection.get("status"))
    }


def _effective_response(run: dict, trace: dict) -> str | None:
    for action in reversed(trace.get("human_actions", [])):
        if action.get("action") == "edit":
            value = (action.get("payload_json") or {}).get("response_text")
            if isinstance(value, str) and value.strip():
                return value.strip()
    result = run.get("result_json") or {}
    value = (result.get("draft") or {}).get("resposta_ao_solicitante")
    if not value:
        value = (result.get("output") or {}).get("message")
    return str(value).strip() if value else None
