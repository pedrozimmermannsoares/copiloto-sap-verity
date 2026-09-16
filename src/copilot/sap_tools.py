"""Read-only SAP tool adapters backed by deterministic local fixtures."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Mapping


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FIXTURES_ROOT = PROJECT_ROOT / "fixtures" / "sap"


class SapToolError(ValueError):
    """Raised by callers that want to turn a structured tool failure into an exception."""


class SapTools:
    """Read-only SAP adapters for configured local sources."""

    def __init__(self, fixtures_root: Path = DEFAULT_FIXTURES_ROOT) -> None:
        self.fixtures_root = Path(fixtures_root)
        self._purchase_orders = self._load_records("purchase_orders.json")
        self._supplier_invoices = self._load_records("supplier_invoices.json")
        self._auth_checks = self._load_records("auth_checks.json")
        self.failures: list[dict[str, Any]] = []

    def _load_records(self, filename: str) -> tuple[dict[str, Any], ...]:
        path = self.fixtures_root / filename
        payload = json.loads(path.read_text(encoding="utf-8"))
        records = payload.get("records")
        if not isinstance(records, list) or not all(isinstance(record, dict) for record in records):
            raise ValueError(f"SAP fixture must contain a records list: {path}")
        return tuple(records)

    @staticmethod
    def _is_missing(value: Any) -> bool:
        return value is None or not str(value).strip()

    @staticmethod
    def _same(left: Any, right: Any) -> bool:
        return str(left).strip().casefold() == str(right).strip().casefold()

    def _success(self, tool: str, record: Mapping[str, Any]) -> dict[str, Any]:
        source_id = str(record["source_id"])
        return {
            "tool": tool,
            "ok": True,
            "source_id": source_id,
            "observed_label": "observed_in_sap_fixture",
            "failure_registered": False,
            "data": copy.deepcopy(dict(record)),
            "error": None,
        }

    def _failure(self, tool: str, code: str, message: str, identifier: Any = None) -> dict[str, Any]:
        source_id = f"SAP-TOOL-ERROR-{tool}-{code}"
        failure = {
            "tool": tool,
            "code": code,
            "message": message,
            "source_id": source_id,
            "identifier": "[omitted]" if identifier is None else str(identifier),
        }
        self.failures.append(failure)
        return {
            "tool": tool,
            "ok": False,
            "source_id": source_id,
            "observed_label": "tool_failure",
            "failure_registered": True,
            "data": None,
            "error": copy.deepcopy(failure),
        }

    def get_purchase_order(self, po: str | None) -> dict[str, Any]:
        tool = "get_purchase_order"
        if self._is_missing(po):
            return self._failure(tool, "missing_identifier", "purchase order identifier is required", po)
        record = next((item for item in self._purchase_orders if self._same(item.get("po"), po)), None)
        if record is None:
            return self._failure(tool, "unknown_identifier", f"unknown purchase order: {po}", po)
        return self._success(tool, record)

    def get_supplier_invoice(
        self,
        doc: str | None = None,
        ref: str | None = None,
        *,
        reference: str | None = None,
        doc_or_ref: str | None = None,
    ) -> dict[str, Any]:
        tool = "get_supplier_invoice"
        if reference is not None:
            if ref is not None and not self._same(ref, reference):
                return self._failure(tool, "conflicting_identifiers", "ref and reference must identify the same invoice", ref)
            ref = reference
        if doc_or_ref is not None:
            if doc is not None or ref is not None:
                return self._failure(tool, "conflicting_identifiers", "use one invoice identifier", doc_or_ref)
            doc = doc_or_ref
        if self._is_missing(doc) and self._is_missing(ref):
            return self._failure(tool, "missing_identifier", "invoice document or reference is required")

        record = next(
            (
                item
                for item in self._supplier_invoices
                if (self._is_missing(doc) or self._same(item.get("document"), doc))
                and (self._is_missing(ref) or self._same(item.get("reference"), ref))
            ),
            None,
        )
        identifier = doc if not self._is_missing(doc) else ref
        if record is None:
            return self._failure(tool, "unknown_identifier", f"unknown supplier invoice: {identifier}", identifier)
        return self._success(tool, record)

    def get_auth_check(self, user: str | None, activity: str | None) -> dict[str, Any]:
        tool = "get_auth_check"
        if self._is_missing(user):
            return self._failure(tool, "missing_user", "user is required", user)
        if self._is_missing(activity):
            return self._failure(tool, "missing_activity", "activity is required", activity)
        record = next(
            (
                item
                for item in self._auth_checks
                if self._same(item.get("user"), user) and self._same(item.get("activity"), activity)
            ),
            None,
        )
        if record is None:
            return self._failure(tool, "unknown_identifier", f"unknown authorization context: {user}/{activity}", activity)
        return self._success(tool, record)

    def failure_log(self) -> tuple[dict[str, Any], ...]:
        return tuple(copy.deepcopy(self.failures))

    def require_success(self, response: Mapping[str, Any]) -> dict[str, Any]:
        """Return data or raise, while preserving the normal structured contract."""

        if not response.get("ok"):
            error = response.get("error") or {}
            raise SapToolError(str(error.get("message", "SAP tool failed")))
        data = response.get("data")
        if not isinstance(data, dict):
            raise SapToolError("SAP tool returned no data")
        return copy.deepcopy(data)


SAPTools = SapTools
SapToolRegistry = SapTools
_default_tools: SapTools | None = None


def _tools_for(fixtures_root: Path | None) -> SapTools:
    global _default_tools
    if fixtures_root is not None:
        return SapTools(fixtures_root)
    if _default_tools is None:
        _default_tools = SapTools()
    return _default_tools


def get_purchase_order(po: str | None, *, fixtures_root: Path | None = None) -> dict[str, Any]:
    return _tools_for(fixtures_root).get_purchase_order(po)


def get_supplier_invoice(
    doc: str | None = None,
    ref: str | None = None,
    *,
    reference: str | None = None,
    doc_or_ref: str | None = None,
    fixtures_root: Path | None = None,
) -> dict[str, Any]:
    return _tools_for(fixtures_root).get_supplier_invoice(
        doc=doc,
        ref=ref,
        reference=reference,
        doc_or_ref=doc_or_ref,
    )


def get_auth_check(user: str | None, activity: str | None, *, fixtures_root: Path | None = None) -> dict[str, Any]:
    return _tools_for(fixtures_root).get_auth_check(user, activity)


__all__ = [
    "SAPTools",
    "SapToolError",
    "SapToolRegistry",
    "SapTools",
    "get_auth_check",
    "get_purchase_order",
    "get_supplier_invoice",
]
