from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RoutingDecision:
    pipeline_version: str
    method: str


def route_ticket(integration: dict[str, Any], ticket_fields: dict[str, Any] | None = None) -> RoutingDecision:
    pipeline_version = str(integration["pipeline_version"])
    return RoutingDecision(
        pipeline_version=pipeline_version,
        method="dealer" if pipeline_version.startswith("DEALER-") else "integration_default",
    )
