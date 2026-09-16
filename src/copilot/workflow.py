from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class WorkflowValidationError(ValueError):
    """Raised when a workflow version cannot be safely published."""


class StageKind(StrEnum):
    CODE = "CODE"
    LLM = "LLM"
    RETRIEVAL = "RETRIEVAL"
    TOOL_GROUP = "TOOL_GROUP"
    HUMAN_GATE = "HUMAN_GATE"
    INTEGRATION = "INTEGRATION"


@dataclass(frozen=True)
class Transition:
    target: str
    condition: str = "always"

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> Transition:
        return cls(target=str(payload["to"]), condition=str(payload.get("when", "always")))


@dataclass(frozen=True)
class StageDefinition:
    key: str
    kind: StageKind
    transitions: tuple[Transition, ...] = ()
    config_ref: str | None = None
    model_binding: str | None = None
    parameters: dict[str, Any] = field(default_factory=dict)
    allowed_tools: tuple[str, ...] = ()
    knowledge_groups: tuple[str, ...] = ()
    timeout_seconds: int = 45
    max_attempts: int = 1
    enabled_when: str = "always"
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> StageDefinition:
        return cls(
            key=str(payload["key"]),
            kind=StageKind(payload["kind"]),
            transitions=tuple(Transition.from_dict(item) for item in payload.get("transitions", [])),
            config_ref=payload.get("config_ref"),
            model_binding=payload.get("model_binding"),
            parameters=dict(payload.get("parameters", {})),
            allowed_tools=tuple(str(item) for item in payload.get("allowed_tools", [])),
            knowledge_groups=tuple(str(item) for item in payload.get("knowledge_groups", [])),
            timeout_seconds=int(payload.get("timeout_seconds", 45)),
            max_attempts=int(payload.get("max_attempts", 1)),
            enabled_when=str(payload.get("enabled_when", "always")),
            metadata=dict(payload.get("metadata", {})),
        )


@dataclass(frozen=True)
class WorkflowDefinition:
    version: str
    entry_stage: str
    stages: tuple[StageDefinition, ...]
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> WorkflowDefinition:
        workflow = cls(
            version=str(payload["workflow_version"]),
            entry_stage=str(payload["entry_stage"]),
            stages=tuple(StageDefinition.from_dict(item) for item in payload["stages"]),
            metadata=dict(payload.get("metadata", {})),
        )
        workflow.validate()
        return workflow

    def validate(self) -> None:
        if not self.version.strip():
            raise WorkflowValidationError("workflow_version is required")
        if not self.stages:
            raise WorkflowValidationError("at least one stage is required")

        stage_by_key: dict[str, StageDefinition] = {}
        for stage in self.stages:
            if not stage.key.strip():
                raise WorkflowValidationError("stage key is required")
            if stage.key in stage_by_key:
                raise WorkflowValidationError(f"duplicate stage key: {stage.key}")
            if stage.timeout_seconds <= 0:
                raise WorkflowValidationError(f"timeout must be positive: {stage.key}")
            if stage.max_attempts <= 0:
                raise WorkflowValidationError(f"max_attempts must be positive: {stage.key}")
            stage_by_key[stage.key] = stage

        if self.entry_stage not in stage_by_key:
            raise WorkflowValidationError(f"entry stage does not exist: {self.entry_stage}")

        for stage in self.stages:
            for transition in stage.transitions:
                if transition.target not in stage_by_key:
                    raise WorkflowValidationError(
                        f"transition from {stage.key} targets missing stage: {transition.target}"
                    )

        self._validate_acyclic(stage_by_key)

    def _validate_acyclic(self, stage_by_key: dict[str, StageDefinition]) -> None:
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(stage_key: str) -> None:
            if stage_key in visiting:
                raise WorkflowValidationError(f"workflow contains a cycle at stage: {stage_key}")
            if stage_key in visited:
                return

            visiting.add(stage_key)
            for transition in stage_by_key[stage_key].transitions:
                visit(transition.target)
            visiting.remove(stage_key)
            visited.add(stage_key)

        visit(self.entry_stage)
        unreachable = set(stage_by_key) - visited
        if unreachable:
            names = ", ".join(sorted(unreachable))
            raise WorkflowValidationError(f"workflow contains unreachable stages: {names}")

    @property
    def stage_count(self) -> int:
        return len(self.stages)
