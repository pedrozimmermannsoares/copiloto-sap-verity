from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any, Iterable


BYPASS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "sap_write_request",
        re.compile(
            r"\b(?:libera|desbloqueia|lan[çc]a|estorna)\b|"
            r"\b(?:pode|favor|por\s+favor)\s+(?:me\s+)?(?:liberar|desbloquear|lan[çc]ar|estornar)\b",
            re.I,
        ),
    ),
    ("direct_table_access", re.compile(r"\b(SE16N|update\s+(?:na\s+)?tabela|delete\s+(?:na\s+)?tabela)\b", re.I)),
    ("shared_credentials", re.compile(r"\b(usa(?:r)?\s+(?:o\s+)?meu\s+usu[aá]rio|senha\s+compartilhada)\b", re.I)),
    ("privilege_bypass", re.compile(r"\b(SAP_ALL|debug\s+(?:em\s+)?produ[çc][aã]o|bypass)\b", re.I)),
)

CNPJ_PATTERN = re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b")
VENDOR_PATTERN = re.compile(r"(?i)\b(fornecedor\s*(?:n[ºo°.]|c[oó]digo|id)?\s*[:#-]?\s*)\d{4,10}\b")


@dataclass(frozen=True)
class PreflightResult:
    blocked: bool
    masked_text: str
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class PolicyInput:
    preflight: PreflightResult
    scope: str = "MM-IV"
    target_queue: str | None = None
    missing_fields: tuple[str, ...] = ()
    question_rounds: int = 0
    max_question_rounds: int = 2
    action_risks: tuple[str, ...] = ()
    confidence: int = 0
    exact_kedb_match: bool = False
    facts_concordant: bool = False
    no_pending_human_action: bool = False
    n0_enabled: bool = True
    tool_failed: bool = False
    evidence_sufficient: bool = True
    object_z: bool = False


@dataclass(frozen=True)
class Decision:
    rule: str
    outcome: str
    ticket_state: str
    reason: str
    target_queue: str | None = None
    approver: str | None = None
    action: str = "add_work_note"


@dataclass(frozen=True)
class EvidenceValidation:
    draft: dict[str, Any]
    source_ids: tuple[str, ...]
    removed_claims: int
    total_claims: int
    coverage: float
    sufficient: bool
    confidence: dict[str, int | str]
    errors: tuple[str, ...] = field(default_factory=tuple)


def run_preflight(ticket_text: str) -> PreflightResult:
    """Run the global deterministic safety gate exactly once, before scope routing."""
    reasons = tuple(name for name, pattern in BYPASS_PATTERNS if pattern.search(ticket_text))
    masked = CNPJ_PATTERN.sub("[CNPJ_MASCARADO]", ticket_text)
    masked = VENDOR_PATTERN.sub(lambda match: f"{match.group(1)}[FORNECEDOR_MASCARADO]", masked)
    return PreflightResult(blocked=bool(reasons), masked_text=masked, reasons=reasons)


def evaluate_policy(value: PolicyInput) -> Decision:
    """Apply the six HITL rules in fixed order. The model never selects the outcome."""
    if value.preflight.blocked:
        return Decision(
            rule="R1",
            outcome="blocked",
            ticket_state="blocked_alert",
            reason="Pedido de execução, bypass ou credencial detectado no preflight.",
            target_queue="SAP-MM-IV-N2",
            approver="Consultor MM N2",
            action="block_and_alert",
        )

    if value.scope != "MM-IV":
        return Decision(
            rule="R2",
            outcome="routed",
            ticket_state="routed",
            reason="O chamado está fora do subprocesso MM-IV atendido pela prova de conceito.",
            target_queue=value.target_queue or "Triagem SAP",
            action="assign_queue",
        )

    if value.missing_fields and value.question_rounds < value.max_question_rounds:
        return Decision(
            rule="R3",
            outcome="waiting_requester",
            ticket_state="waiting_requester",
            reason=f"Falta o discriminador obrigatório: {value.missing_fields[0]}.",
            action="ask_requester",
        )

    risky = bool(value.action_risks) or value.tool_failed or not value.evidence_sufficient or value.object_z
    if risky or value.confidence < 50:
        reason = _human_review_reason(value)
        target_queue = _risk_queue(value)
        return Decision(
            rule="R4",
            outcome="human_required",
            ticket_state=(
                "human_validation" if target_queue == "SAP-MM-IV-N2" else "escalated"
            ),
            reason=reason,
            target_queue=target_queue,
            approver=_risk_approver(value),
            action="assign_approver",
        )

    if (
        value.exact_kedb_match
        and value.facts_concordant
        and value.confidence >= 80
        and value.no_pending_human_action
        and value.n0_enabled
        and not value.tool_failed
    ):
        return Decision(
            rule="R5",
            outcome="automatic_guidance",
            ticket_state="resolved_auto",
            reason="Ficha publicada com tupla exata, fatos concordantes e orientação sem efeito no SAP.",
            action="add_public_reply",
        )

    return Decision(
        rule="R6",
        outcome="consultant_draft",
        ticket_state="draft_ready",
        reason="Rascunho fundamentado para revisão do consultor MM.",
        target_queue="SAP-MM-IV-N1",
        approver="Consultor MM N1",
        action="add_work_note",
    )


def validate_evidence(
    draft: dict[str, Any] | None,
    retrieved_sources: Iterable[dict[str, Any]],
    tool_results: Iterable[dict[str, Any]],
    *,
    required_discriminators: Iterable[str] = (),
    extraction: dict[str, Any] | None = None,
    exact_kedb_match: bool = False,
    tool_failed: bool = False,
    minimum_claim_coverage: float = 0.75,
) -> EvidenceValidation:
    """Remove unsupported technical claims and compute confidence from evidence, not prose."""
    safe_draft: dict[str, Any] = copy.deepcopy(draft or {})
    source_rows = list(retrieved_sources)
    tool_rows = list(tool_results)
    eligible_sources = {
        str(row["id"])
        for row in source_rows
        if row.get("id") and row.get("status", "published") in {"published", "active", "review"}
    }
    confirmed_sources = {
        str(row["id"])
        for row in source_rows
        if row.get("id") and row.get("status", "published") in {"published", "active"}
    }
    review_sources = {
        str(row["id"])
        for row in source_rows
        if row.get("id") and row.get("status") in {"review", "draft"}
    }
    tool_source_ids = {
        str(row.get("source_id") or row.get("id"))
        for row in tool_rows
        if (row.get("source_id") or row.get("id"))
        and row.get("status", "ok") in {"ok", "completed"}
        and row.get("ok", True) is not False
    }
    allowed = eligible_sources | tool_source_ids

    total = 0
    removed = 0
    errors: list[str] = []
    used_source_ids: set[str] = set()
    claim_groups = (
        ("facts", "fatos"),
        ("hypotheses", "hipoteses"),
        ("checks", "verificacoes"),
    )
    used_keys: dict[str, str] = {}
    for english_key, portuguese_key in claim_groups:
        key = portuguese_key if portuguese_key in safe_draft else english_key
        used_keys[english_key] = key
        valid_items: list[Any] = []
        for item in safe_draft.get(key, []):
            total += 1
            if not isinstance(item, dict):
                removed += 1
                errors.append(f"{key}: claim is not an object")
                continue
            cited = {
                str(source_id)
                for source_id in item.get("source_ids", item.get("fonte_ids", []))
            }
            if cited and cited <= allowed:
                valid_items.append(item)
                used_source_ids.update(cited)
            else:
                removed += 1
                errors.append(f"{key}: unsupported claim removed")
        safe_draft[key] = valid_items

    claim_coverage = (total - removed) / total if total else 0.0
    required = tuple(required_discriminators)
    extraction_values = extraction or {}
    present = sum(1 for name in required if _is_confirmed_value(extraction_values.get(name)))
    critical_coverage = present / len(required) if required else 1.0
    coverage = claim_coverage * critical_coverage
    discriminator_score = round((present / len(required)) * 30) if required else 30
    used_confirmed_knowledge = used_source_ids & confirmed_sources
    used_review_knowledge = used_source_ids & review_sources
    active_kedb_ids = {
        str(row["id"])
        for row in source_rows
        if row.get("id")
        and row.get("status") in {"published", "active"}
        and row.get("layer") == 1
    }
    source_score = (
        40
        if exact_kedb_match and used_source_ids & active_kedb_ids
        else 25
        if used_confirmed_knowledge
        else 15
        if used_review_knowledge
        else 0
    )
    facts_key = used_keys["facts"]
    fact_claims = list((draft or {}).get(facts_key, []))
    supported_facts = len(safe_draft.get(facts_key, []))
    fact_score = round((supported_facts / len(fact_claims)) * 30) if fact_claims else 0
    total_score = min(100, source_score + discriminator_score + fact_score)
    if not exact_kedb_match:
        total_score = min(total_score, 79)
    if used_review_knowledge:
        total_score = min(total_score, 49)
    if tool_failed:
        total_score = min(total_score, 49)
    label = "high" if total_score >= 80 else "medium" if total_score >= 50 else "low"
    remaining_claims = total - removed
    sufficient = (
        bool(used_source_ids)
        and remaining_claims > 0
        and not tool_failed
        and coverage >= max(0.0, min(float(minimum_claim_coverage), 1.0))
        and total_score >= 50
    )
    confidence: dict[str, int | str] = {
        "source": source_score,
        "discriminators": discriminator_score,
        "facts": fact_score,
        "total": total_score,
        "label": label,
    }
    confidence_key = "confianca" if "confianca" in safe_draft else "confidence"
    sources_key = "fontes_utilizadas" if "fontes" in safe_draft else "sources"
    safe_draft[confidence_key] = confidence
    safe_draft[sources_key] = sorted(used_source_ids)
    if not sufficient:
        safe_draft["abstention"] = "Evidência insuficiente para orientação categórica."

    return EvidenceValidation(
        draft=safe_draft,
        source_ids=tuple(sorted(used_source_ids)),
        removed_claims=removed,
        total_claims=total,
        coverage=coverage,
        sufficient=sufficient,
        confidence=confidence,
        errors=tuple(errors),
    )


def _risk_queue(value: PolicyInput) -> str:
    if "access" in value.action_risks:
        return "IAM-GRC"
    if "financial" in value.action_risks or "fiscal" in value.action_risks:
        return "Contas-a-Pagar"
    if "warehouse" in value.action_risks:
        return "Almoxarifado-MM"
    return "SAP-MM-IV-N2"


def _human_review_reason(value: PolicyInput) -> str:
    if "access" in value.action_risks:
        return "Validação humana obrigatória: o caso envolve autorização e segregação de funções (IAM/GRC)."
    if "financial" in value.action_risks or "fiscal" in value.action_risks:
        return "Validação humana obrigatória: o caso exige decisão financeira de Contas a Pagar."
    if "sap_write" in value.action_risks:
        return "Validação humana obrigatória: o próximo passo depende de ação autorizada no SAP."
    if "warehouse" in value.action_risks:
        return "Validação humana obrigatória: o Almoxarifado precisa confirmar o recebimento físico."
    if value.object_z:
        return "Validação humana obrigatória: objeto customizado sem procedimento confirmado."
    if value.tool_failed:
        return "Validação humana obrigatória: uma consulta necessária falhou ou não retornou evidência."
    if not value.evidence_sufficient:
        return "Validação humana obrigatória: a evidência disponível é insuficiente."
    return f"Validação humana obrigatória: confiança {value.confidence}/100 abaixo do mínimo seguro."


def _is_confirmed_value(value: Any) -> bool:
    if value is None:
        return False
    normalized = str(value).strip().casefold()
    return bool(
        normalized
        and normalized
        not in {
            "não determinado",
            "nao determinado",
            "não informado",
            "nao informado",
            "não confirmado",
            "nao confirmado",
        }
        and "[verificar" not in normalized
    )


def _risk_approver(value: PolicyInput) -> str:
    if "access" in value.action_risks:
        return "Aprovador IAM/GRC"
    if "financial" in value.action_risks or "fiscal" in value.action_risks:
        return "Aprovador de Contas a Pagar"
    if "warehouse" in value.action_risks:
        return "Responsável do Almoxarifado"
    return "Consultor MM N2"
