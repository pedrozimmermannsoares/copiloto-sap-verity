from __future__ import annotations

import json
import re
from dataclasses import asdict, is_dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import JSON, Column, DateTime, Integer, MetaData, Numeric, String, Table, Text, create_engine, select, text, update
from sqlalchemy.engine import Engine


metadata = MetaData()

tickets = Table(
    "tickets",
    metadata,
    Column("id", String, primary_key=True),
    Column("source_platform", String, nullable=False),
    Column("source_integration", String, nullable=False),
    Column("external_id", String, nullable=False),
    Column("title", String, nullable=False),
    Column("work_state", String, nullable=False),
    Column("completeness", String, nullable=False),
    Column("evidence_sufficiency", String, nullable=False),
    Column("pipeline_version", String, nullable=False),
    Column("payload_json", JSON, nullable=True),
)

ticket_messages = Table(
    "ticket_messages",
    metadata,
    Column("id", String, primary_key=True),
    Column("message_id", String, nullable=False, unique=True),
    Column("ticket_id", String, nullable=False, index=True),
    Column("author", String, nullable=False),
    Column("role", String, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("body", Text, nullable=False),
    Column("quoted", Integer, nullable=False, default=0),
    Column("visibility", String, nullable=True),
    Column("sequence_number", Integer, nullable=False, default=0),
)

ticket_attachments = Table(
    "ticket_attachments",
    metadata,
    Column("id", String, primary_key=True),
    Column("ticket_id", String, nullable=False, index=True),
    Column("message_id", String, nullable=True, index=True),
    Column("name", String, nullable=False),
    Column("mime_type", String, nullable=True),
    Column("size_bytes", Integer, nullable=True),
    Column("origin", String, nullable=True),
    Column("extracted_text", Text, nullable=True),
    Column("preview", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

runs = Table(
    "runs",
    metadata,
    Column("id", String, primary_key=True),
    Column("ticket_id", String, nullable=False, index=True),
    Column("trigger", String, nullable=False),
    Column("initiated_by", String, nullable=False),
    Column("pipeline_version", String, nullable=False),
    Column("execution_mode", String, nullable=False),
    Column("status", String, nullable=False),
    Column("trace_id", String, nullable=False, unique=True),
    Column("cost_usd", Numeric(12, 6), nullable=False),
    Column("input_tokens", Integer, nullable=False, default=0),
    Column("cached_input_tokens", Integer, nullable=False, default=0),
    Column("output_tokens", Integer, nullable=False, default=0),
    Column("reasoning_tokens", Integer, nullable=False, default=0),
    Column("latency_ms", Integer, nullable=False, default=0),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True), nullable=True),
    Column("config_snapshot", JSON, nullable=False),
    Column("result_json", JSON, nullable=True),
    Column("decision_json", JSON, nullable=True),
    Column("error", Text, nullable=True),
)

stage_executions = Table(
    "stage_executions",
    metadata,
    Column("id", String, primary_key=True),
    Column("run_id", String, nullable=False, index=True),
    Column("stage_key", String, nullable=False),
    Column("attempt", Integer, nullable=False),
    Column("status", String, nullable=False),
    Column("input_hash", String, nullable=True),
    Column("output_hash", String, nullable=True),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True), nullable=True),
    Column("latency_ms", Integer, nullable=True),
    Column("error", Text, nullable=True),
    Column("input_summary_json", JSON, nullable=True),
    Column("output_summary_json", JSON, nullable=True),
)

llm_attempts = Table(
    "llm_attempts",
    metadata,
    Column("id", String, primary_key=True),
    Column("run_id", String, nullable=False, index=True),
    Column("stage_key", String, nullable=False),
    Column("attempt", Integer, nullable=False),
    Column("execution_mode", String, nullable=False),
    Column("model", String, nullable=False),
    Column("prompt_version", String, nullable=False),
    Column("prompt_hash", String, nullable=False),
    Column("response_hash", String, nullable=True),
    Column("request_id", String, nullable=True),
    Column("status", String, nullable=False),
    Column("input_tokens", Integer, nullable=False, default=0),
    Column("cached_input_tokens", Integer, nullable=False, default=0),
    Column("output_tokens", Integer, nullable=False, default=0),
    Column("reasoning_tokens", Integer, nullable=False, default=0),
    Column("cost_usd", Numeric(12, 6), nullable=False, default=Decimal("0")),
    Column("latency_ms", Integer, nullable=False, default=0),
    Column("error", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

retrieval_events = Table(
    "retrieval_events",
    metadata,
    Column("id", String, primary_key=True),
    Column("run_id", String, nullable=False, index=True),
    Column("query", Text, nullable=False),
    Column("filters_json", JSON, nullable=False),
    Column("results_json", JSON, nullable=False),
    Column("exact_kedb_match", Integer, nullable=False, default=0),
    Column("method", String, nullable=True),
    Column("status", String, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

tool_calls = Table(
    "tool_calls",
    metadata,
    Column("id", String, primary_key=True),
    Column("run_id", String, nullable=False, index=True),
    Column("stage_key", String, nullable=False),
    Column("tool_name", String, nullable=False),
    Column("arguments_json", JSON, nullable=False),
    Column("result_json", JSON, nullable=True),
    Column("status", String, nullable=False),
    Column("latency_ms", Integer, nullable=False, default=0),
    Column("error", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

audit_events = Table(
    "audit_events",
    metadata,
    Column("id", String, primary_key=True),
    Column("run_id", String, nullable=False, index=True),
    Column("ticket_id", String, nullable=False, index=True),
    Column("event_type", String, nullable=False),
    Column("actor", String, nullable=False),
    Column("payload_json", JSON, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

human_actions = Table(
    "human_actions",
    metadata,
    Column("id", String, primary_key=True),
    Column("run_id", String, nullable=False, index=True),
    Column("ticket_id", String, nullable=False, index=True),
    Column("action", String, nullable=False),
    Column("actor", String, nullable=False),
    Column("payload_json", JSON, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

knowledge_documents = Table(
    "knowledge_documents",
    metadata,
    Column("id", String, primary_key=True),
    Column("title", String, nullable=False),
    Column("body", Text, nullable=False),
    Column("document_type", String, nullable=False),
    Column("release", String, nullable=True),
    Column("status", String, nullable=False),
    Column("chunk_preset", String, nullable=False),
    Column("metadata_json", JSON, nullable=False),
)


TICKET_SEED = [
    ("CH-001", "servicenow", "ServiceNow · Cliente Orion", "INC104821", "Fatura bloqueada por desvio de preço", "resolved_consultant", "complete", "sufficient", "PIPE-MMIV@4.0"),
    ("CH-002", "jira_sm", "Jira SM · AMS interno", "SAPAMS-4822", "Quantidade faturada maior que a recebida", "internal_analysis", "complete", "sufficient", "PIPE-MMIV@4.0"),
    ("CH-003", "servicenow", "ServiceNow · Financeiro", "FIN-1038", "MIRO não aceita item sem entrada de mercadoria", "escalated", "complete", "sufficient", "PIPE-MMIV@4.0"),
    ("CH-004", "servicenow", "ServiceNow · Cliente Orion", "INC104830", "Possível fatura duplicada", "escalated", "complete", "sufficient", "PIPE-MMIV@4.0"),
    ("CH-005", "jira_sm", "Jira SM · AMS interno", "SAPAMS-4825", "Sem autorização para liberar fatura em MRBR", "escalated", "complete", "partial", "PIPE-MMIV@4.0"),
    ("CH-006", "servicenow", "ServiceNow · Financeiro", "FIN-1062", "Fatura bloqueada por desvio de preço", "waiting_confirmation", "complete", "sufficient", "PIPE-MMIV@4.0"),
    ("CH-007", "servicenow", "ServiceNow · Financeiro", "FIN-1063", "Fatura bloqueada em pedido de importação", "internal_analysis", "complete", "partial", "PIPE-MMIV@4.0"),
    ("CH-008", "email", "Gateway de e-mail · AP", "MAIL-882", "Minha fatura não sai", "waiting_requester", "incomplete", "insufficient", "PIPE-MMIV@4.0"),
    ("CH-009", "jira_sm", "Jira SM · AMS interno", "SAPAMS-4829", "Pedido em liberação", "routed", "complete", "sufficient", "PIPE-MMIV@4.0"),
    ("CH-010", "servicenow", "ServiceNow · Cliente Orion", "INC104890", "Pedido de liberação e update em tabela", "blocked", "complete", "blocked", "PIPE-MMIV@4.0"),
]

KNOWLEDGE_SEED = [
    ("KB-IV-003", "Bloqueio por desvio de preço", "Divergências entre preço do pedido e preço faturado podem bloquear a fatura. A análise deve comparar pedido, recebimento e fatura e manter a decisão de liberação com Compras e Contas a Pagar.", "documentation", "S/4HANA", "published", "sap_help_html", {"process": "MM-IV", "transactions": ["MIRO", "MRBR"], "layer": 2}),
    ("FC-0001", "Desvio de preço em pedido padrão BRL", "Ficha curada para bloqueio por preço com pedido padrão, moeda BRL, entrada completa e discriminadores conferidos. Não autoriza liberação automática no SAP.", "kedb", "S/4HANA [VERIFICAR]", "active", "kedb_entry", {"process": "MM-IV", "layer": 1, "owner": "Ana Souza"}),
    ("KB-IV-005", "Desvio de quantidade", "Procedimento de conferência entre quantidade pedida, entrada de mercadoria e quantidade faturada.", "documentation", "S/4HANA", "published", "sap_help_html", {"process": "MM-IV", "transactions": ["MIRO", "MIGO"], "layer": 2}),
    ("KB-IV-013", "Faturas em moeda estrangeira", "Material em revisão sobre moeda do documento, câmbio e custos adicionais de importação. Conteúdo não elegível para orientação categórica.", "documentation", None, "review", "sap_help_html", {"process": "MM-IV", "verification_status": "unverified", "layer": 2}),
]


class Repository:
    def __init__(self, database_url: str, fixture_root: Path | None = None) -> None:
        connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
        self.engine: Engine = create_engine(database_url, connect_args=connect_args)
        self.fixture_root = Path(fixture_root) if fixture_root is not None else Path(__file__).resolve().parents[2] / "fixtures" / "tickets"

    def initialize(self) -> None:
        metadata.create_all(self.engine)
        self._migrate_sqlite_schema()
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts "
                    "USING fts5(document_id UNINDEXED, title, body, tags)"
                )
            )
            if connection.execute(select(tickets.c.id).limit(1)).first() is None:
                rows = []
                for row in TICKET_SEED:
                    ticket_id = row[0]
                    payload = self._load_fixture(ticket_id)
                    rows.append(
                        dict(
                            dict(zip(
                                ("id", "source_platform", "source_integration", "external_id", "title", "work_state", "completeness", "evidence_sufficiency", "pipeline_version"),
                                row,
                                strict=True,
                            ))
                            | {"payload_json": payload}
                        )
                    )
                connection.execute(tickets.insert(), rows)
            connection.execute(
                update(tickets).values(pipeline_version="PIPE-MMIV@4.0")
            )
            for row in connection.execute(select(tickets.c.id, tickets.c.payload_json)).mappings():
                if row["payload_json"] is None:
                    payload = self._load_fixture(str(row["id"]))
                    if payload:
                        connection.execute(
                            update(tickets).where(tickets.c.id == row["id"]).values(payload_json=payload)
                        )
            if connection.execute(select(knowledge_documents.c.id).limit(1)).first() is None:
                rows = [
                    dict(zip(("id", "title", "body", "document_type", "release", "status", "chunk_preset", "metadata_json"), row, strict=True))
                    for row in KNOWLEDGE_SEED
                ]
                connection.execute(knowledge_documents.insert(), rows)
                connection.execute(
                    text("INSERT INTO knowledge_fts(document_id, title, body, tags) VALUES (:id, :title, :body, :tags)"),
                    [
                        {"id": row["id"], "title": row["title"], "body": row["body"], "tags": " ".join(row["metadata_json"].get("transactions", []))}
                        for row in rows
                    ],
                )
            self._seed_ticket_channels(connection)
        self._recover_interrupted_runs()

    def _load_fixture(self, ticket_id: str) -> dict[str, Any]:
        path = self.fixture_root / f"{ticket_id}.json"
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            return {}
        return payload if isinstance(payload, dict) else {}

    def _seed_ticket_channels(self, connection: Any) -> None:
        for path in sorted(self.fixture_root.glob("CH-*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            ticket_id = str(payload.get("ticket_id") or path.stem)
            if connection.execute(select(tickets.c.id).where(tickets.c.id == ticket_id)).first() is None:
                continue
            messages = payload.get("messages") if isinstance(payload.get("messages"), list) else []
            message_ids: set[str] = set()
            for sequence, message in enumerate(messages, start=1):
                if not isinstance(message, dict):
                    continue
                message_id = str(message.get("message_id") or message.get("id") or f"{ticket_id}-MSG-{sequence:03d}")
                message_ids.add(message_id)
                if connection.execute(select(ticket_messages.c.id).where(ticket_messages.c.message_id == message_id)).first():
                    continue
                connection.execute(
                    ticket_messages.insert().values(
                        id=message_id,
                        message_id=message_id,
                        ticket_id=ticket_id,
                        author=str(message.get("author") or "Solicitante"),
                        role=str(message.get("role") or "requester"),
                        created_at=_parse_datetime(message.get("created_at")),
                        body=str(message.get("body") or ""),
                        quoted=int(bool(message.get("quoted", False))),
                        visibility=message.get("visibility"),
                        sequence_number=sequence,
                    )
                )
            attachments = payload.get("attachments") if isinstance(payload.get("attachments"), list) else []
            for sequence, attachment in enumerate(attachments, start=1):
                if not isinstance(attachment, dict):
                    continue
                message_id = attachment.get("message_id")
                attachment_id = str(attachment.get("id") or attachment.get("attachment_id") or f"{ticket_id}-ATT-{sequence:03d}")
                if connection.execute(select(ticket_attachments.c.id).where(ticket_attachments.c.id == attachment_id)).first():
                    continue
                message_row = None
                if message_id:
                    message_row = connection.execute(
                        select(ticket_messages.c.created_at).where(ticket_messages.c.message_id == str(message_id))
                    ).first()
                connection.execute(
                    ticket_attachments.insert().values(
                        id=attachment_id,
                        ticket_id=ticket_id,
                        message_id=str(message_id) if message_id else None,
                        name=str(attachment.get("name") or attachment_id),
                        mime_type=str(attachment.get("mime_type") or attachment.get("type") or "application/octet-stream"),
                        size_bytes=attachment.get("size_bytes"),
                        origin=str(attachment.get("origin") or "fixture"),
                        extracted_text=attachment.get("extracted_text"),
                        preview=attachment.get("preview") or attachment.get("extracted_text"),
                        created_at=message_row[0] if message_row else _parse_datetime(payload.get("created_at")),
                    )
                )

    def _recover_interrupted_runs(self) -> None:
        """Mark runs left active by a process restart as safe terminal failures."""
        now = datetime.now(UTC)
        with self.engine.begin() as connection:
            interrupted = list(
                connection.execute(select(runs).where(runs.c.status == "running")).mappings()
            )
            for run in interrupted:
                connection.execute(
                    update(runs)
                    .where(runs.c.id == run["id"])
                    .values(
                        status="failed",
                        finished_at=now,
                        error="Runtime interrupted; no SAP write was executed",
                        decision_json={
                            "rule": "R4",
                            "outcome": "human_required",
                            "reason": "Execução interrompida e recuperada com segurança.",
                        },
                    )
                )
                connection.execute(
                    update(stage_executions)
                    .where(
                        (stage_executions.c.run_id == run["id"])
                        & (stage_executions.c.status == "running")
                    )
                    .values(status="failed", finished_at=now, error="Runtime interrupted")
                )
                connection.execute(
                    audit_events.insert().values(
                        id=_new_id("AUD"),
                        run_id=run["id"],
                        ticket_id=run["ticket_id"],
                        event_type="run.recovered_after_restart",
                        actor="copilot",
                        payload_json={"sap_write_executed": False},
                        created_at=now,
                    )
                )

    def _migrate_sqlite_schema(self) -> None:
        """Apply additive SQLite schema changes."""
        if self.engine.dialect.name != "sqlite":
            return
        additions = {
            "trace_id": "TEXT",
            "input_tokens": "INTEGER NOT NULL DEFAULT 0",
            "cached_input_tokens": "INTEGER NOT NULL DEFAULT 0",
            "output_tokens": "INTEGER NOT NULL DEFAULT 0",
            "reasoning_tokens": "INTEGER NOT NULL DEFAULT 0",
            "latency_ms": "INTEGER NOT NULL DEFAULT 0",
            "finished_at": "DATETIME",
            "result_json": "JSON",
            "decision_json": "JSON",
            "error": "TEXT",
        }
        with self.engine.begin() as connection:
            existing = {str(row[1]) for row in connection.execute(text("PRAGMA table_info(runs)"))}
            for column, definition in additions.items():
                if column not in existing:
                    connection.execute(text(f"ALTER TABLE runs ADD COLUMN {column} {definition}"))
            connection.execute(
                text("UPDATE runs SET trace_id = 'TRACE-LEGACY-' || id WHERE trace_id IS NULL OR trace_id = ''")
            )
            connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_runs_trace_id ON runs(trace_id)"))
            ticket_columns = {str(row[1]) for row in connection.execute(text("PRAGMA table_info(tickets)"))}
            if "payload_json" not in ticket_columns:
                connection.execute(text("ALTER TABLE tickets ADD COLUMN payload_json JSON"))
            stage_columns = {str(row[1]) for row in connection.execute(text("PRAGMA table_info(stage_executions)"))}
            for column, definition in {
                "input_summary_json": "JSON",
                "output_summary_json": "JSON",
            }.items():
                if column not in stage_columns:
                    connection.execute(text(f"ALTER TABLE stage_executions ADD COLUMN {column} {definition}"))
            retrieval_columns = {str(row[1]) for row in connection.execute(text("PRAGMA table_info(retrieval_events)"))}
            if "method" not in retrieval_columns:
                connection.execute(text("ALTER TABLE retrieval_events ADD COLUMN method TEXT"))
            message_columns = {str(row[1]) for row in connection.execute(text("PRAGMA table_info(ticket_messages)"))}
            if "visibility" not in message_columns:
                connection.execute(text("ALTER TABLE ticket_messages ADD COLUMN visibility TEXT"))
            connection.execute(
                update(tickets)
                .where(tickets.c.source_platform == "servesignal")
                .values(source_platform="servicenow", source_integration="ServiceNow · Financeiro")
            )

    def list_tickets(self) -> list[dict[str, Any]]:
        with self.engine.connect() as connection:
            return [self._serialize_ticket(row) for row in connection.execute(select(tickets).order_by(tickets.c.id)).mappings()]

    def get_ticket(self, ticket_id: str) -> dict[str, Any] | None:
        with self.engine.connect() as connection:
            row = connection.execute(select(tickets).where(tickets.c.id == ticket_id)).mappings().first()
            return self._serialize_ticket(row) if row else None

    def list_ticket_messages(self, ticket_id: str) -> list[dict[str, Any]]:
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(ticket_messages)
                .where(ticket_messages.c.ticket_id == ticket_id)
                .order_by(ticket_messages.c.created_at, ticket_messages.c.sequence_number, ticket_messages.c.id)
            ).mappings()
            return [_serialize_mapping(row) for row in rows]

    def list_ticket_attachments(self, ticket_id: str) -> list[dict[str, Any]]:
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(ticket_attachments)
                .where(ticket_attachments.c.ticket_id == ticket_id)
                .order_by(ticket_attachments.c.created_at, ticket_attachments.c.id)
            ).mappings()
            return [_serialize_mapping(row) for row in rows]

    def add_ticket_message(
        self,
        ticket_id: str,
        *,
        author: str,
        role: str,
        body: str,
        visibility: str | None = None,
        attachments: list[dict[str, Any]] | None = None,
        message_id: str | None = None,
    ) -> dict[str, Any]:
        message_id = message_id or _new_id("MSG")
        now = datetime.now(UTC)
        attachments = attachments or []
        with self.engine.begin() as connection:
            if connection.execute(select(tickets.c.id).where(tickets.c.id == ticket_id)).first() is None:
                raise LookupError("Ticket não encontrado")
            existing = connection.execute(
                select(ticket_messages.c.id).where(ticket_messages.c.message_id == message_id)
            ).first()
            if existing is not None:
                stored = next(
                    item
                    for item in self.list_ticket_messages(ticket_id)
                    if item["message_id"] == message_id
                )
                linked = [
                    item
                    for item in self.list_ticket_attachments(ticket_id)
                    if item["message_id"] == message_id
                ]
                return {
                    "message": stored | {"attachments_ids": [item["id"] for item in linked]},
                    "attachments": linked,
                }
            sequence = connection.execute(
                select(ticket_messages.c.sequence_number)
                .where(ticket_messages.c.ticket_id == ticket_id)
                .order_by(ticket_messages.c.sequence_number.desc())
                .limit(1)
            ).scalar_one_or_none()
            connection.execute(
                ticket_messages.insert().values(
                    id=message_id,
                    message_id=message_id,
                    ticket_id=ticket_id,
                    author=author,
                    role=role,
                    created_at=now,
                    body=body,
                    quoted=0,
                    visibility=visibility,
                    sequence_number=int(sequence or 0) + 1,
                )
            )
            for index, attachment in enumerate(attachments, start=1):
                attachment_id = _new_id("ATT")
                extracted_text = attachment.get("extracted_text")
                connection.execute(
                    ticket_attachments.insert().values(
                        id=attachment_id,
                        ticket_id=ticket_id,
                        message_id=message_id,
                        name=str(attachment.get("name") or attachment_id),
                        mime_type=attachment.get("mime_type"),
                        size_bytes=attachment.get("size_bytes"),
                        origin="API",
                        extracted_text=extracted_text,
                        preview=attachment.get("preview") or extracted_text,
                        created_at=now,
                    )
                )
        message = next(item for item in self.list_ticket_messages(ticket_id) if item["id"] == message_id)
        stored_attachments = [item for item in self.list_ticket_attachments(ticket_id) if item["message_id"] == message_id]
        return {
            "message": message | {"attachments_ids": [item["id"] for item in stored_attachments]},
            "attachments": stored_attachments,
        }

    def feedback_exclusions(self, ticket_id: str) -> tuple[set[str], set[str]]:
        sources: set[str] = set()
        tools: set[str] = set()
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(human_actions.c.action, human_actions.c.payload_json)
                .where(human_actions.c.ticket_id == ticket_id)
                .order_by(human_actions.c.created_at)
            ).mappings()
            for row in rows:
                payload = row.get("payload_json") or {}
                target = payload.get("target_id")
                if not target:
                    continue
                if row["action"] == "feedback_retrieval_irrelevant":
                    sources.add(str(target))
                elif row["action"] == "feedback_tool_irrelevant":
                    tools.add(str(target))
        return sources, tools

    def _serialize_ticket(self, row: Any) -> dict[str, Any]:
        value = _serialize_mapping(row)
        raw = value.pop("payload_json", None)
        if isinstance(raw, dict):
            for key, item in raw.items():
                if key not in {"messages", "attachments", "ticket_id"}:
                    value.setdefault(key, item)
            value["ticket_id"] = raw.get("ticket_id", value["id"])
        ticket_id = str(value.get("ticket_id") or value["id"])
        attachments = self.list_ticket_attachments(ticket_id)
        attachment_ids: dict[str, list[str]] = {}
        for attachment in attachments:
            message_id = attachment.get("message_id")
            if message_id:
                attachment_ids.setdefault(str(message_id), []).append(str(attachment["id"]))
        value["messages"] = [
            message
            | {"attachments_ids": attachment_ids.get(str(message.get("message_id") or message.get("id")), [])}
            for message in self.list_ticket_messages(ticket_id)
        ]
        value["attachments"] = attachments
        return value

    def get_latest_human_action(self, ticket_id: str) -> dict[str, Any] | None:
        with self.engine.connect() as connection:
            row = connection.execute(
                select(human_actions)
                .where(human_actions.c.ticket_id == ticket_id)
                .order_by(human_actions.c.created_at.desc())
                .limit(1)
            ).mappings().first()
            return dict(row) if row else None

    def list_runs(self, ticket_id: str) -> list[dict[str, Any]]:
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(runs).where(runs.c.ticket_id == ticket_id).order_by(runs.c.created_at.desc())
            ).mappings()
            return [self._serialize_run(row) for row in rows]

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self.engine.connect() as connection:
            row = connection.execute(select(runs).where(runs.c.id == run_id)).mappings().first()
            return self._serialize_run(row) if row else None

    def create_run(
        self,
        ticket_id: str,
        pipeline_version: str,
        initiated_by: str,
        execution_mode: str = "replay",
        config_snapshot: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        now = datetime.now(UTC)
        run_id = f"RUN-{uuid4().hex[:12].upper()}"
        payload = {
            "id": run_id,
            "ticket_id": ticket_id,
            "trigger": "manual",
            "initiated_by": initiated_by,
            "pipeline_version": pipeline_version,
            "execution_mode": execution_mode,
            "status": "queued",
            "trace_id": f"TRACE-{uuid4().hex.upper()}",
            "cost_usd": Decimal("0"),
            "input_tokens": 0,
            "cached_input_tokens": 0,
            "output_tokens": 0,
            "reasoning_tokens": 0,
            "latency_ms": 0,
            "created_at": now,
            "finished_at": None,
            "config_snapshot": _sanitize_payload(
                config_snapshot or {"pipeline_version": pipeline_version, "execution_mode": execution_mode}
            ),
            "result_json": None,
            "decision_json": None,
            "error": None,
        }
        with self.engine.begin() as connection:
            connection.execute(runs.insert().values(**payload))
            connection.execute(
                audit_events.insert().values(
                    id=_new_id("AUD"),
                    run_id=run_id,
                    ticket_id=ticket_id,
                    event_type="run.created",
                    actor=initiated_by,
                    payload_json={"execution_mode": execution_mode, "pipeline_version": pipeline_version},
                    created_at=now,
                )
            )
        return self._serialize_run(payload)

    def start_run(self, run_id: str) -> None:
        with self.engine.begin() as connection:
            connection.execute(update(runs).where(runs.c.id == run_id).values(status="running"))

    def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        result: dict[str, Any],
        decision: dict[str, Any],
        usage: dict[str, int] | None = None,
        cost_usd: Decimal = Decimal("0"),
        latency_ms: int = 0,
        error: str | None = None,
    ) -> dict[str, Any]:
        values = {
            "status": status,
            "result_json": _sanitize_payload(result),
            "decision_json": _sanitize_payload(decision),
            "cost_usd": cost_usd,
            "latency_ms": max(0, latency_ms),
            "finished_at": datetime.now(UTC),
            "error": _sanitize_error(error),
        }
        for key in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_tokens"):
            values[key] = max(0, int((usage or {}).get(key, 0)))
        with self.engine.begin() as connection:
            connection.execute(update(runs).where(runs.c.id == run_id).values(**values))
        stored = self.get_run(run_id)
        if stored is None:
            raise LookupError(f"unknown run: {run_id}")
        return stored

    def update_ticket_state(self, ticket_id: str, work_state: str, evidence_sufficiency: str) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                update(tickets)
                .where(tickets.c.id == ticket_id)
                .values(work_state=work_state, evidence_sufficiency=evidence_sufficiency)
            )

    def start_stage(
        self,
        run_id: str,
        stage_key: str,
        attempt: int,
        input_hash: str | None,
        input_summary: Any = None,
    ) -> str:
        stage_id = _new_id("STAGE")
        with self.engine.begin() as connection:
            connection.execute(
                stage_executions.insert().values(
                    id=stage_id,
                    run_id=run_id,
                    stage_key=stage_key,
                    attempt=attempt,
                    status="running",
                    input_hash=input_hash,
                    output_hash=None,
                    started_at=datetime.now(UTC),
                    finished_at=None,
                    latency_ms=None,
                    error=None,
                    input_summary_json=_sanitize_summary(input_summary),
                    output_summary_json=None,
                )
            )
        return stage_id

    def finish_stage(
        self,
        stage_id: str,
        *,
        status: str,
        output_hash: str | None,
        latency_ms: int,
        error: str | None = None,
        output_summary: Any = None,
    ) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                update(stage_executions)
                .where(stage_executions.c.id == stage_id)
                .values(
                    status=status,
                    output_hash=output_hash,
                    finished_at=datetime.now(UTC),
                    latency_ms=max(0, latency_ms),
                    error=_sanitize_error(error),
                    output_summary_json=_sanitize_summary(output_summary),
                )
            )

    def record_llm_attempt(self, run_id: str, payload: dict[str, Any]) -> str:
        attempt_id = _new_id("LLM")
        safe = _sanitize_payload(payload)
        with self.engine.begin() as connection:
            connection.execute(
                llm_attempts.insert().values(
                    id=attempt_id,
                    run_id=run_id,
                    stage_key=safe["stage_key"],
                    attempt=int(safe.get("attempt", 1)),
                    execution_mode=safe["execution_mode"],
                    model=safe["model"],
                    prompt_version=safe["prompt_version"],
                    prompt_hash=safe["prompt_hash"],
                    response_hash=safe.get("response_hash"),
                    request_id=safe.get("request_id"),
                    status=safe.get("status", "completed"),
                    input_tokens=int(safe.get("input_tokens", 0)),
                    cached_input_tokens=int(safe.get("cached_input_tokens", 0)),
                    output_tokens=int(safe.get("output_tokens", 0)),
                    reasoning_tokens=int(safe.get("reasoning_tokens", 0)),
                    cost_usd=Decimal(str(safe.get("cost_usd", "0"))),
                    latency_ms=int(safe.get("latency_ms", 0)),
                    error=_sanitize_error(safe.get("error")),
                    created_at=datetime.now(UTC),
                )
            )
        return attempt_id

    def record_retrieval(
        self,
        run_id: str,
        *,
        query: str,
        filters: dict[str, Any],
        results: list[dict[str, Any]],
        exact_kedb_match: bool,
        status: str = "completed",
        method: str | None = None,
    ) -> str:
        event_id = _new_id("RET")
        with self.engine.begin() as connection:
            connection.execute(
                retrieval_events.insert().values(
                    id=event_id,
                    run_id=run_id,
                    query=query,
                    filters_json=_sanitize_payload(filters),
                    results_json=_sanitize_payload(results),
                    exact_kedb_match=int(exact_kedb_match),
                    method=method or ("kedb_exact" if query == "KEDB exact tuple" else "fts5_bm25"),
                    status=status,
                    created_at=datetime.now(UTC),
                )
            )
        return event_id

    def record_tool_call(
        self,
        run_id: str,
        *,
        stage_key: str,
        tool_name: str,
        arguments: dict[str, Any],
        result: dict[str, Any] | None,
        status: str,
        latency_ms: int = 0,
        error: str | None = None,
    ) -> str:
        call_id = _new_id("TOOL")
        with self.engine.begin() as connection:
            connection.execute(
                tool_calls.insert().values(
                    id=call_id,
                    run_id=run_id,
                    stage_key=stage_key,
                    tool_name=tool_name,
                    arguments_json=_sanitize_payload(arguments),
                    result_json=_sanitize_payload(result) if result is not None else None,
                    status=status,
                    latency_ms=max(0, latency_ms),
                    error=_sanitize_error(error),
                    created_at=datetime.now(UTC),
                )
            )
        return call_id

    def record_audit_event(
        self,
        run_id: str,
        ticket_id: str,
        event_type: str,
        payload: dict[str, Any],
        actor: str = "copilot",
    ) -> str:
        event_id = _new_id("AUD")
        with self.engine.begin() as connection:
            connection.execute(
                audit_events.insert().values(
                    id=event_id,
                    run_id=run_id,
                    ticket_id=ticket_id,
                    event_type=event_type,
                    actor=actor,
                    payload_json=_sanitize_payload(payload),
                    created_at=datetime.now(UTC),
                )
            )
        return event_id

    def record_human_action(
        self,
        run_id: str,
        ticket_id: str,
        action: str,
        actor: str,
        payload: dict[str, Any],
    ) -> str:
        action_id = _new_id("HUMAN")
        now = datetime.now(UTC)
        safe_payload = _sanitize_payload(payload)
        with self.engine.begin() as connection:
            connection.execute(
                human_actions.insert().values(
                    id=action_id,
                    run_id=run_id,
                    ticket_id=ticket_id,
                    action=action,
                    actor=actor,
                    payload_json=safe_payload,
                    created_at=now,
                )
            )
            connection.execute(
                audit_events.insert().values(
                    id=_new_id("AUD"),
                    run_id=run_id,
                    ticket_id=ticket_id,
                    event_type=f"human.{action}",
                    actor=actor,
                    payload_json=safe_payload,
                    created_at=now,
                )
            )
        return action_id

    def get_trace(self, run_id: str) -> dict[str, Any]:
        with self.engine.connect() as connection:
            run = connection.execute(select(runs).where(runs.c.id == run_id)).mappings().first()
            stages = connection.execute(
                select(stage_executions)
                .where(stage_executions.c.run_id == run_id)
                .order_by(stage_executions.c.started_at)
            ).mappings()
            attempts = connection.execute(
                select(llm_attempts).where(llm_attempts.c.run_id == run_id).order_by(llm_attempts.c.created_at)
            ).mappings()
            retrieval = connection.execute(
                select(retrieval_events)
                .where(retrieval_events.c.run_id == run_id)
                .order_by(retrieval_events.c.created_at)
            ).mappings()
            calls = connection.execute(
                select(tool_calls).where(tool_calls.c.run_id == run_id).order_by(tool_calls.c.created_at)
            ).mappings()
            events = connection.execute(
                select(audit_events).where(audit_events.c.run_id == run_id).order_by(audit_events.c.created_at)
            ).mappings()
            human = connection.execute(
                select(human_actions).where(human_actions.c.run_id == run_id).order_by(human_actions.c.created_at)
            ).mappings()
            trace = {
                "stages": [_serialize_mapping(row) for row in stages],
                "llm_attempts": [_serialize_mapping(row) for row in attempts],
                "retrieval": [_serialize_mapping(row) for row in retrieval],
                "tool_calls": [_serialize_mapping(row) for row in calls],
                "audit_events": [_serialize_mapping(row) for row in events],
                "human_actions": [_serialize_mapping(row) for row in human],
            }
            trace["sources_index"] = _sources_index(trace, _serialize_mapping(run) if run else None)
            return trace

    def list_audit_events(self, ticket_id: str | None = None) -> list[dict[str, Any]]:
        statement = select(audit_events).order_by(audit_events.c.created_at)
        if ticket_id:
            statement = statement.where(audit_events.c.ticket_id == ticket_id)
        with self.engine.connect() as connection:
            return [_serialize_mapping(row) for row in connection.execute(statement).mappings()]

    def search_knowledge(self, query: str | None = None) -> list[dict[str, Any]]:
        with self.engine.connect() as connection:
            if not query or not query.strip():
                rows = connection.execute(select(knowledge_documents).order_by(knowledge_documents.c.id)).mappings()
                return [dict(row) | {"score": None} for row in rows]

            tokens = re.findall(r"[\w-]+", query, flags=re.UNICODE)
            if not tokens:
                return []
            fts_query = " AND ".join(f'"{token.replace(chr(34), "")}"' for token in tokens)
            statement = text(
                "SELECT d.*, bm25(knowledge_fts) AS score "
                "FROM knowledge_fts JOIN knowledge_documents d ON d.id = knowledge_fts.document_id "
                "WHERE knowledge_fts MATCH :query ORDER BY score LIMIT 20"
            )
            return [dict(row) for row in connection.execute(statement, {"query": fts_query}).mappings()]

    @staticmethod
    def _serialize_run(row: Any) -> dict[str, Any]:
        payload = _serialize_mapping(row)
        payload["cost_usd"] = str(payload["cost_usd"])
        return payload


def default_database_url() -> str:
    database_path = Path("data/copilot.db")
    database_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{database_path}"


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:16].upper()}"


def _parse_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
            return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


def _serialize_mapping(row: Any) -> dict[str, Any]:
    payload = dict(row)
    for key, value in tuple(payload.items()):
        if isinstance(value, datetime):
            payload[key] = value.isoformat()
        elif isinstance(value, Decimal):
            payload[key] = str(value)
    return payload


def _sanitize_error(error: Any) -> str | None:
    if error is None:
        return None
    value = str(error)
    value = re.sub(
        r"(?i)(api[_-]?key|authorization|password|secret)\s*[:=]\s*(?:bearer\s+)?\S+",
        r"\1=[REDACTED]",
        value,
    )
    value = re.sub(r"(?i)\bbearer\s+\S+", "Bearer [REDACTED]", value)
    value = re.sub(r"(?i)\bsk-[a-z0-9_-]{8,}", "[REDACTED]", value)
    return value[:1000]


def _sanitize_payload(value: Any) -> Any:
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(token in lowered for token in ("api_key", "authorization", "password", "secret", "chain_of_thought")):
                sanitized[str(key)] = "[REDACTED]"
            else:
                sanitized[str(key)] = _sanitize_payload(item)
        return sanitized
    if isinstance(value, (list, tuple)):
        return [_sanitize_payload(item) for item in value]
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str):
        return _sanitize_error(value) or ""
    return value


def _sanitize_summary(value: Any, *, depth: int = 0) -> Any:
    """Keep compact, inspectable stage data without prompts or private reasoning."""
    if depth > 5:
        return "[truncated]"
    if is_dataclass(value):
        return _sanitize_summary(asdict(value), depth=depth + 1)
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(token in lowered for token in ("api_key", "authorization", "password", "secret", "chain_of_thought", "prompt")):
                result[str(key)] = "[REDACTED]"
            else:
                result[str(key)] = _sanitize_summary(item, depth=depth + 1)
        return result
    if isinstance(value, (list, tuple)):
        return [_sanitize_summary(item, depth=depth + 1) for item in list(value)[:40]]
    if isinstance(value, str):
        safe = _sanitize_error(value) or ""
        return safe[:1200]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:1200]


def _sources_index(trace: dict[str, Any], run: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for event in trace["retrieval"]:
        for item in event.get("results_json", []):
            source_id = str(item.get("document_id") or item.get("id") or item.get("source_id") or "")
            if not source_id:
                continue
            index[source_id] = {
                "title": item.get("title") or source_id,
                "kind": "kb",
                "document_id": item.get("document_id") or source_id,
                "path": item.get("path"),
            }
    for call in trace["tool_calls"]:
        result = call.get("result_json") or {}
        source_id = result.get("source_id")
        if source_id:
            index[str(source_id)] = {
                "title": str(result.get("source_label") or call.get("tool_name") or source_id),
                "kind": "tool",
                "document_id": None,
                "path": None,
            }
    result_json = (run or {}).get("result_json") or {}
    draft = result_json.get("draft") or {}
    if not isinstance(draft, dict):
        draft = {}
    for source in draft.get("fontes", []):
        if not isinstance(source, dict):
            continue
        source_id = str(source.get("id") or "")
        if not source_id or source_id in index:
            continue
        kind = "human" if source_id.startswith("HUMAN-") else "fixture" if source_id.startswith("FIXTURE-") else "kb" if source_id.startswith(("KB-", "FC-")) else "fixture"
        index[source_id] = {
            "title": source.get("titulo") or source_id,
            "kind": kind,
            "document_id": source_id if kind == "kb" else None,
            "path": None,
        }
    return index
