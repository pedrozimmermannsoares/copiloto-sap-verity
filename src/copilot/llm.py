"""LLM adapters for the two-call MM-IV prompt contract.

The replay adapter is the default so the prototype remains deterministic and
offline.  The OpenAI adapter is deliberately small: policy, retrieval, SAP
tools and human authorization stay outside this module.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


LOGGER = logging.getLogger(__name__)
PROJECT_ROOT = Path(__file__).resolve().parents[2]

EXTRACTION_PROMPT_VERSION = "extract-identify@1.0.0"
DRAFT_PROMPT_VERSION = "diagnose-plan@1.0.0"
EXTRACTION_SCHEMA_VERSION = "extraction@1.0.0"
DRAFT_SCHEMA_VERSION = "draft@1.0.0"
DEFAULT_MODEL = "gpt-5.6-luna"
DEFAULT_OPENROUTER_MODEL = "openai/gpt-5.6-luna"
DEFAULT_REPLAY_MODEL = "recorded:mmiv-v1"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class LLMAdapterError(RuntimeError):
    """Base error for adapter configuration, request and response failures."""


class LLMConfigurationError(LLMAdapterError):
    """Raised when a selected provider is not configured safely."""


class LLMRequestError(LLMAdapterError):
    """Raised when the provider request fails without exposing provider data."""


class LLMRateLimitError(LLMRequestError):
    """Raised when the provider reports temporary capacity or rate limiting."""


class LLMResponseError(LLMAdapterError):
    """Raised when a provider response cannot satisfy its local schema."""


class ReplayCaseNotFound(LLMAdapterError):
    """Raised when a replay operation has no explicit recorded case."""


class SchemaValidationError(ValueError):
    """Small JSON Schema subset validator error used before accepting model data."""


@dataclass(frozen=True)
class AttemptTelemetry:
    """Safe metadata for one provider attempt; never contains prompts or output."""

    call_id: str
    attempt_id: str
    operation: str
    attempt: int
    model: str
    prompt_version: str
    schema_version: str
    status: str
    response_id: str | None
    input_tokens: int | None
    cached_input_tokens: int | None
    output_tokens: int | None
    reasoning_tokens: int | None
    latency_ms: float
    input_hash: str
    output_hash: str | None = None
    error_type: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "call_id": self.call_id,
            "attempt_id": self.attempt_id,
            "operation": self.operation,
            "attempt": self.attempt,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "schema_version": self.schema_version,
            "status": self.status,
            "response_id": self.response_id,
            "input_tokens": self.input_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "output_tokens": self.output_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "latency_ms": self.latency_ms,
            "input_hash": self.input_hash,
            "output_hash": self.output_hash,
            "error_type": self.error_type,
        }


class LLMAdapter(Protocol):
    """Interface consumed by the MM-IV executor."""

    def extract(self, ticket: Mapping[str, Any]) -> dict[str, Any]:
        """Extract and identify a ticket in one structured call."""

    def generate(self, context: Mapping[str, Any]) -> dict[str, Any]:
        """Generate a grounded diagnosis and correction-plan draft."""


def _read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise LLMConfigurationError(f"LLM schema or replay file not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise LLMConfigurationError(f"invalid JSON resource: {path.name}") from exc
    if not isinstance(value, dict):
        raise LLMConfigurationError(f"JSON resource must contain an object: {path.name}")
    return value


def _prompt_path(root: Path, prompt_name: str) -> Path:
    roots = [root / "prompts", root / "data" / "prompts"]
    configured = os.environ.get("COPILOT_PROMPT_WRITE_ROOT")
    if configured:
        roots.append(Path(configured))
    candidates: list[tuple[tuple[int, int, int], Path]] = []
    pattern = re.compile(rf"^{re.escape(prompt_name)}\.v(\d+)\.(\d+)\.(\d+)\.md$")
    for prompt_root in dict.fromkeys(roots):
        if not prompt_root.exists():
            continue
        for path in prompt_root.glob(f"{prompt_name}.v*.md"):
            match = pattern.fullmatch(path.name)
            if match:
                candidates.append((tuple(int(part) for part in match.groups()), path))
    if not candidates:
        return root / "prompts" / f"{prompt_name}.v1.0.0.md"
    return max(candidates, key=lambda item: item[0])[1]


def _prompt_id(path: Path) -> str:
    match = re.fullmatch(r"(.+)\.v(\d+\.\d+\.\d+)\.md", path.name)
    if match is None:
        raise LLMConfigurationError(f"invalid versioned prompt filename: {path.name}")
    return f"{match.group(1)}@{match.group(2)}"


def _resource_paths(root: Path) -> tuple[Path, Path, Path, Path]:
    schema_dir = root / "schemas"
    return (
        _prompt_path(root, "extract-identify"),
        _prompt_path(root, "diagnose-plan"),
        schema_dir / "extraction.v1.json",
        schema_dir / "draft.v1.json",
    )


def _hash_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _hash_json(value: Any) -> str:
    return _hash_text(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def _normalized_replay_value(value: Any) -> Any:
    if isinstance(value, str):
        return " ".join(value.split()).casefold()
    if isinstance(value, Mapping):
        return {
            str(key): _normalized_replay_value(item)
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        }
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return [_normalized_replay_value(item) for item in value]
    return value


def replay_context_hash(context: Mapping[str, Any]) -> str:
    ticket = context.get("ticket") if isinstance(context.get("ticket"), Mapping) else {}
    human_context = {
        str(key): value
        for key, value in (context.get("human_context") or {}).items()
        if (isinstance(value, str) and value.strip()) or value is True
    }
    payload = {
        "ticket_id": context.get("ticket_id"),
        "messages": [
            {"role": item.get("role"), "body": item.get("body")}
            for item in ticket.get("messages", [])
            if isinstance(item, Mapping)
        ],
        "attachments": [
            {"name": item.get("name"), "extracted_text": item.get("extracted_text")}
            for item in ticket.get("attachments", [])
            if isinstance(item, Mapping)
        ],
        "human_context": human_context,
    }
    return _hash_json(_normalized_replay_value(payload))


def _replace_replay_marker(value: Any, source_id: str) -> Any:
    if isinstance(value, str):
        return value.replace("HUMAN-CONTEXT", source_id)
    if isinstance(value, dict):
        return {key: _replace_replay_marker(item, source_id) for key, item in value.items()}
    if isinstance(value, list):
        return [_replace_replay_marker(item, source_id) for item in value]
    return value


def _validate_type(value: Any, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


def validate_json_schema(value: Any, schema: Mapping[str, Any], path: str = "$") -> None:
    """Validate the strict subset used by OpenAI Structured Outputs.

    Keeping this local avoids making schema acceptance depend on a second
    service or a heavy validation package.  The schemas in ``schemas/`` only
    use the keywords implemented here.
    """

    expected_type = schema.get("type")
    if isinstance(expected_type, list):
        if not any(_validate_type(value, item) for item in expected_type):
            raise SchemaValidationError(f"{path}: expected one of {expected_type}")
    elif isinstance(expected_type, str) and not _validate_type(value, expected_type):
        raise SchemaValidationError(f"{path}: expected {expected_type}")

    if "const" in schema and value != schema["const"]:
        raise SchemaValidationError(f"{path}: expected constant")
    if "enum" in schema and value not in schema["enum"]:
        raise SchemaValidationError(f"{path}: value is not allowed")

    if isinstance(value, str):
        if len(value) < int(schema.get("minLength", 0)):
            raise SchemaValidationError(f"{path}: string is too short")
        if "pattern" in schema and re.search(str(schema["pattern"]), value) is None:
            raise SchemaValidationError(f"{path}: string does not match pattern")

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            raise SchemaValidationError(f"{path}: number is below minimum")
        if "maximum" in schema and value > schema["maximum"]:
            raise SchemaValidationError(f"{path}: number is above maximum")

    if isinstance(value, list):
        if len(value) < int(schema.get("minItems", 0)):
            raise SchemaValidationError(f"{path}: array has too few items")
        if "items" in schema:
            for index, item in enumerate(value):
                validate_json_schema(item, schema["items"], f"{path}[{index}]")

    if isinstance(value, dict):
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        for key in required:
            if key not in value:
                raise SchemaValidationError(f"{path}.{key}: required property is missing")
        if schema.get("additionalProperties") is False:
            unexpected = set(value) - set(properties)
            if unexpected:
                raise SchemaValidationError(f"{path}: unexpected property {sorted(unexpected)[0]}")
        for key, child_schema in properties.items():
            if key in value:
                validate_json_schema(value[key], child_schema, f"{path}.{key}")


def _value(response: Any, key: str, default: Any = None) -> Any:
    if isinstance(response, Mapping):
        return response.get(key, default)
    return getattr(response, key, default)


def _response_id(response: Any) -> str | None:
    value = _value(response, "id")
    return str(value) if value else None


def _usage_value(usage: Any, key: str) -> int | None:
    value = _value(usage, key)
    if isinstance(value, int) and value >= 0:
        return value
    return None


def _response_usage(response: Any) -> tuple[int | None, int | None, int | None, int | None]:
    usage = _value(response, "usage")
    if usage is None:
        return None, None, None, None
    input_tokens = _usage_value(usage, "input_tokens")
    if input_tokens is None:
        input_tokens = _usage_value(usage, "prompt_tokens")
    input_details = _value(usage, "input_tokens_details") or _value(usage, "prompt_tokens_details")
    cached_input_tokens = _usage_value(input_details, "cached_tokens") if input_details is not None else None
    output_tokens = _usage_value(usage, "output_tokens")
    if output_tokens is None:
        output_tokens = _usage_value(usage, "completion_tokens")
    reasoning_tokens = _usage_value(usage, "reasoning_tokens")
    details = _value(usage, "output_tokens_details") or _value(usage, "completion_tokens_details")
    if reasoning_tokens is None and details is not None:
        reasoning_tokens = _usage_value(details, "reasoning_tokens")
    return input_tokens, cached_input_tokens, output_tokens, reasoning_tokens


def _text_from_content(content: Any) -> str | None:
    if isinstance(content, str):
        return content
    text = _value(content, "text")
    if isinstance(text, str):
        return text
    if isinstance(text, Mapping):
        nested = text.get("value")
        if isinstance(nested, str):
            return nested
    return None


def _response_text(response: Any) -> str:
    provider_error = _value(response, "error")
    if provider_error:
        code = _value(provider_error, "code")
        if str(code) == "429":
            raise LLMRateLimitError("OpenRouter temporarily rate-limited the selected model")
        raise LLMRequestError("OpenRouter returned a provider error envelope")
    direct = _value(response, "output_text")
    if isinstance(direct, str) and direct.strip():
        return direct
    if isinstance(direct, Mapping):
        nested = direct.get("value")
        if isinstance(nested, str) and nested.strip():
            return nested
        if direct:
            return json.dumps(direct, ensure_ascii=False)

    output = _value(response, "output", [])
    if isinstance(output, Sequence) and not isinstance(output, (str, bytes, bytearray)):
        for item in output:
            content = _value(item, "content", [])
            if isinstance(content, Sequence) and not isinstance(content, (str, bytes, bytearray)):
                for part in content:
                    part_type = _value(part, "type")
                    text = _text_from_content(part)
                    if text and (part_type in (None, "output_text", "text") or not part_type):
                        return text
    choices = _value(response, "choices", [])
    if isinstance(choices, Sequence) and choices:
        message = _value(choices[0], "message")
        content = _value(message, "content")
        if isinstance(content, str) and content.strip():
            return content
    raise LLMResponseError("provider response did not contain output text")


def _parse_json(text: str) -> dict[str, Any]:
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```(?:json)?\s*", "", candidate, flags=re.IGNORECASE)
        candidate = re.sub(r"\s*```$", "", candidate)
    try:
        value = json.loads(candidate)
    except json.JSONDecodeError as exc:
        raise SchemaValidationError("response is not valid JSON") from exc
    if not isinstance(value, dict):
        raise SchemaValidationError("response JSON must be an object")
    return value


def _validate_grounded_draft(value: Mapping[str, Any]) -> None:
    """Enforce the citation relationship that plain JSON Schema cannot express."""

    source_ids = {source["id"] for source in value["fontes"]}
    for field in ("fatos", "hipoteses", "verificacoes"):
        for index, item in enumerate(value[field]):
            for source_id in item["fonte_ids"]:
                if source_id not in source_ids:
                    raise SchemaValidationError(
                        f"$.{field}[{index}].fonte_ids: unknown source id"
                    )


def _case_id(value: Any) -> str | None:
    if isinstance(value, str):
        return value
    if isinstance(value, Mapping):
        for key in ("case_id", "ticket_id", "id"):
            candidate = value.get(key)
            if candidate is not None:
                return str(candidate)
        nested = value.get("ticket")
        if nested is not value:
            return _case_id(nested)
    for key in ("case_id", "ticket_id", "id"):
        candidate = getattr(value, key, None)
        if candidate is not None:
            return str(candidate)
    return None


class ReplayAdapter:
    """Deterministic adapter backed by versioned JSON responses."""

    provider = "replay"
    model = DEFAULT_REPLAY_MODEL

    def __init__(self, replay_dir: Path | str | None = None, *, root: Path | str | None = None) -> None:
        project_root = Path(root) if root is not None else PROJECT_ROOT
        self.replay_dir = Path(replay_dir) if replay_dir is not None else project_root / "replay"
        _, _, extraction_schema_path, draft_schema_path = _resource_paths(project_root)
        self._extraction_schema = _read_json(extraction_schema_path)
        self._draft_schema = _read_json(draft_schema_path)
        self._cases: dict[str, dict[str, Any]] = {}
        for path in sorted(self.replay_dir.glob("CH-*.json")):
            payload = _read_json(path)
            case_id = str(payload.get("case_id", path.stem))
            if payload.get("replay_version") != "replay-mmiv@1.0.0":
                raise LLMConfigurationError(f"unsupported replay version: {path.name}")
            extraction = payload.get("extraction")
            draft = payload.get("draft")
            if not isinstance(extraction, dict) or not isinstance(draft, dict):
                raise LLMConfigurationError(f"replay case must contain extraction and draft: {path.name}")
            validate_json_schema(extraction, self._extraction_schema)
            validate_json_schema(draft, self._draft_schema)
            variants: dict[str, dict[str, Any]] = {}
            for context_hash, patch in (payload.get("context_variants") or {}).items():
                if not re.fullmatch(r"[a-f0-9]{64}", str(context_hash)) or not isinstance(patch, dict):
                    raise LLMConfigurationError(f"invalid replay context variant: {path.name}")
                variant = copy.deepcopy(draft)
                variant.update(copy.deepcopy(patch))
                validate_json_schema(variant, self._draft_schema)
                variants[str(context_hash)] = variant
            self._cases[case_id] = {
                "extraction": extraction,
                "draft": draft,
                "context_variants": variants,
                "strict_context_variants": bool(payload.get("strict_context_variants")),
            }
        if not self._cases:
            raise LLMConfigurationError(f"no replay cases found in {self.replay_dir}")
        self.telemetry: list[dict[str, Any]] = []
        self.last_call_telemetry: list[dict[str, Any]] = []

    def configure_stage(
        self, stage_key: str, parameters: Mapping[str, Any], model: str | None = None
    ) -> None:
        self.stage_config = {
            **getattr(self, "stage_config", {}),
            stage_key: {"parameters": copy.deepcopy(dict(parameters)), "model": model},
        }

    @property
    def case_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._cases))

    def extract(self, ticket: Mapping[str, Any]) -> dict[str, Any]:
        case_id = _case_id(ticket)
        case = self._get_case(case_id)
        result = copy.deepcopy(case["extraction"])
        self._record(case_id, "extract", result)
        return result

    def generate(self, context: Mapping[str, Any]) -> dict[str, Any]:
        case_id = _case_id(context)
        case = self._get_case(case_id)
        human_context = {
            str(key): value
            for key, value in (context.get("human_context") or {}).items()
            if (isinstance(value, str) and value.strip()) or value is True
        }
        context_hash = replay_context_hash(context) if human_context else None
        if context_hash and case["strict_context_variants"]:
            try:
                result = copy.deepcopy(case["context_variants"][context_hash])
            except KeyError as exc:
                raise ReplayCaseNotFound(
                    f"replay_input_not_recorded:{case_id}:{context_hash}"
                ) from exc
        else:
            result = copy.deepcopy(
                case["context_variants"].get(context_hash, case["draft"])
            )
        source_id = str(context.get("human_source_id") or "HUMAN-CONTEXT")
        result = _replace_replay_marker(result, source_id)
        self._record(case_id, "generate", result, context_hash=context_hash)
        return result

    def _get_case(self, case_id: str | None) -> dict[str, Any]:
        if not case_id:
            raise ReplayCaseNotFound("replay requires an explicit ticket or case id")
        try:
            return self._cases[case_id]
        except KeyError as exc:
            raise ReplayCaseNotFound(f"no replay response for case {case_id}") from exc

    def _record(
        self,
        case_id: str | None,
        operation: str,
        result: dict[str, Any],
        *,
        context_hash: str | None = None,
    ) -> None:
        record = {
            "provider": self.provider,
            "model": self.model,
            "operation": operation,
            "case_id": case_id,
            "status": "replay",
            "response_id": (
                f"replay:{case_id}:{operation}:{context_hash[:12]}"
                if context_hash
                else f"replay:{case_id}:{operation}"
            ),
            "context_hash": context_hash,
            "input_tokens": None,
            "cached_input_tokens": None,
            "output_tokens": None,
            "reasoning_tokens": None,
            "latency_ms": 0.0,
            "output_hash": _hash_json(result),
        }
        self.telemetry.append(record)
        self.last_call_telemetry = [record]


class OpenAIResponsesAdapter:
    """OpenAI Responses API adapter using strict Structured Outputs."""

    provider = "openai"

    def __init__(
        self,
        client: Any | None = None,
        *,
        api_key: str | None = None,
        root: Path | str | None = None,
        model: str = DEFAULT_MODEL,
        extract_model: str | None = None,
        generate_model: str | None = None,
        timeout_seconds: float = 45.0,
        max_schema_retries: int = 1,
        reasoning_effort: str = "low",
        request_extra_body: Mapping[str, Any] | None = None,
        base_url: str | None = None,
    ) -> None:
        if timeout_seconds <= 0:
            raise LLMConfigurationError("LLM timeout must be positive")
        if max_schema_retries < 0:
            raise LLMConfigurationError("LLM schema retries cannot be negative")
        if reasoning_effort not in {"low", "medium", "high"}:
            raise LLMConfigurationError("reasoning effort must be low, medium or high")

        project_root = Path(root) if root is not None else PROJECT_ROOT
        extraction_prompt_path, draft_prompt_path, extraction_schema_path, draft_schema_path = _resource_paths(project_root)
        try:
            self._extraction_prompt = extraction_prompt_path.read_text(encoding="utf-8")
            self._draft_prompt = draft_prompt_path.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise LLMConfigurationError(f"LLM prompt file not found: {exc.filename}") from exc
        self._extraction_schema = _read_json(extraction_schema_path)
        self._draft_schema = _read_json(draft_schema_path)
        self.extraction_prompt_path = extraction_prompt_path
        self.draft_prompt_path = draft_prompt_path
        self.extraction_prompt_version = _prompt_id(extraction_prompt_path)
        self.draft_prompt_version = _prompt_id(draft_prompt_path)

        self._client = client
        if self._client is None:
            if not api_key:
                raise LLMConfigurationError("OPENAI_API_KEY is required when the openai provider is selected")
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise LLMConfigurationError("openai package is required for the openai provider") from exc
            client_options: dict[str, Any] = {"api_key": api_key, "timeout": timeout_seconds}
            if base_url:
                client_options["base_url"] = base_url
            self._client = OpenAI(**client_options)

        self.extract_model = extract_model or model
        self.generate_model = generate_model or model
        self.timeout_seconds = float(timeout_seconds)
        self.max_schema_retries = min(int(max_schema_retries), 1)
        self.reasoning_effort = reasoning_effort
        self.stage_output_tokens = {"extract_identify": 800, "diagnose_plan": 1600}
        self.request_extra_body = copy.deepcopy(dict(request_extra_body or {}))
        self.telemetry: list[dict[str, Any]] = []
        self.last_call_telemetry: list[dict[str, Any]] = []

    def extract(self, ticket: Mapping[str, Any]) -> dict[str, Any]:
        return self._call(
            operation="extract",
            model=self.extract_model,
            prompt=self._extraction_prompt,
            prompt_version=self.extraction_prompt_version,
            schema_version=EXTRACTION_SCHEMA_VERSION,
            schema_name="extract_identify_v1",
            schema=self._extraction_schema,
            input_value=ticket,
            max_output_tokens=self.stage_output_tokens["extract_identify"],
        )

    def generate(self, context: Mapping[str, Any]) -> dict[str, Any]:
        return self._call(
            operation="generate",
            model=self.generate_model,
            prompt=self._draft_prompt,
            prompt_version=self.draft_prompt_version,
            schema_version=DRAFT_SCHEMA_VERSION,
            schema_name="diagnose_plan_v1",
            schema=self._draft_schema,
            input_value=context,
            max_output_tokens=self.stage_output_tokens["diagnose_plan"],
        )

    def configure_stage(
        self, stage_key: str, parameters: Mapping[str, Any], model: str | None = None
    ) -> None:
        if stage_key in self.stage_output_tokens and parameters.get("max_output_tokens") is not None:
            value = int(parameters["max_output_tokens"])
            if not 1 <= value <= 10000:
                raise LLMConfigurationError("max_output_tokens must be between 1 and 10000")
            self.stage_output_tokens[stage_key] = value
        if parameters.get("reasoning_effort") is not None:
            effort = str(parameters["reasoning_effort"])
            if effort not in {"low", "medium", "high"}:
                raise LLMConfigurationError("reasoning effort must be low, medium or high")
            self.reasoning_effort = effort
        if model:
            if stage_key == "extract_identify":
                self.extract_model = model
            elif stage_key == "diagnose_plan":
                self.generate_model = model

    def test_connection(self) -> None:
        if self.provider == "openrouter" and getattr(self, "transport", "responses") == "chat_completions":
            self._client.chat.completions.create(
                model=self.extract_model,
                messages=[{"role": "user", "content": "Responda apenas OK."}],
                max_completion_tokens=8,
                extra_body=copy.deepcopy(self.request_extra_body),
            )
            return
        self._client.responses.create(
            model=self.extract_model,
            input="Responda apenas OK.",
            max_output_tokens=8,
            store=False,
        )

    def _call(
        self,
        *,
        operation: str,
        model: str,
        prompt: str,
        prompt_version: str,
        schema_version: str,
        schema_name: str,
        schema: Mapping[str, Any],
        input_value: Mapping[str, Any],
        max_output_tokens: int,
    ) -> dict[str, Any]:
        call_id = f"llm-{_hash_text(f'{operation}:{time.time_ns()}')[:16]}"
        input_text = json.dumps(input_value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        input_hash = _hash_text(input_text)
        call_records: list[dict[str, Any]] = []

        for attempt in range(1, self.max_schema_retries + 2):
            request_input = input_text
            if attempt > 1:
                request_input += "\n\nRetorne somente um objeto JSON que corresponda estritamente ao schema fornecido."
            started = time.monotonic()
            response_id: str | None = None
            input_tokens: int | None = None
            cached_input_tokens: int | None = None
            output_tokens: int | None = None
            reasoning_tokens: int | None = None
            try:
                response = self._create_provider_response(
                    model=model,
                    prompt=prompt,
                    request_input=request_input,
                    max_output_tokens=max_output_tokens,
                    schema_name=schema_name,
                    schema=schema,
                )
                response_id = _response_id(response)
                input_tokens, cached_input_tokens, output_tokens, reasoning_tokens = _response_usage(response)
                raw_text = _response_text(response)
                parsed = _parse_json(raw_text)
                validate_json_schema(parsed, schema)
                if operation == "generate":
                    _validate_grounded_draft(parsed)
            except SchemaValidationError as exc:
                record = self._record_attempt(
                    call_id=call_id,
                    operation=operation,
                    attempt=attempt,
                    model=model,
                    prompt_version=prompt_version,
                    schema_version=schema_version,
                    status="schema_error",
                    response_id=response_id,
                    input_tokens=input_tokens,
                    cached_input_tokens=cached_input_tokens,
                    output_tokens=output_tokens,
                    reasoning_tokens=reasoning_tokens,
                    started=started,
                    input_hash=input_hash,
                    output_hash=None,
                    error_type=type(exc).__name__,
                )
                call_records.append(record)
                if attempt <= self.max_schema_retries:
                    continue
                self.last_call_telemetry = call_records
                raise LLMResponseError(
                    f"{operation} response failed schema validation after {attempt} attempt(s)"
                ) from exc
            except LLMResponseError as exc:
                record = self._record_attempt(
                    call_id=call_id,
                    operation=operation,
                    attempt=attempt,
                    model=model,
                    prompt_version=prompt_version,
                    schema_version=schema_version,
                    status="response_error",
                    response_id=response_id,
                    input_tokens=input_tokens,
                    cached_input_tokens=cached_input_tokens,
                    output_tokens=output_tokens,
                    reasoning_tokens=reasoning_tokens,
                    started=started,
                    input_hash=input_hash,
                    output_hash=None,
                    error_type=type(exc).__name__,
                )
                call_records.append(record)
                self.last_call_telemetry = call_records
                raise
            except LLMRequestError as exc:
                record = self._record_attempt(
                    call_id=call_id,
                    operation=operation,
                    attempt=attempt,
                    model=model,
                    prompt_version=prompt_version,
                    schema_version=schema_version,
                    status="request_error",
                    response_id=response_id,
                    input_tokens=input_tokens,
                    cached_input_tokens=cached_input_tokens,
                    output_tokens=output_tokens,
                    reasoning_tokens=reasoning_tokens,
                    started=started,
                    input_hash=input_hash,
                    output_hash=None,
                    error_type=type(exc).__name__,
                )
                call_records.append(record)
                if attempt <= self.max_schema_retries:
                    time.sleep(0.5 * attempt)
                    continue
                self.last_call_telemetry = call_records
                raise
            except Exception as exc:
                record = self._record_attempt(
                    call_id=call_id,
                    operation=operation,
                    attempt=attempt,
                    model=model,
                    prompt_version=prompt_version,
                    schema_version=schema_version,
                    status="request_error",
                    response_id=response_id,
                    input_tokens=input_tokens,
                    cached_input_tokens=cached_input_tokens,
                    output_tokens=output_tokens,
                    reasoning_tokens=reasoning_tokens,
                    started=started,
                    input_hash=input_hash,
                    output_hash=None,
                    error_type=type(exc).__name__,
                )
                call_records.append(record)
                self.last_call_telemetry = call_records
                raise LLMRequestError("LLM Responses request failed; provider details were not recorded") from None

            record = self._record_attempt(
                call_id=call_id,
                operation=operation,
                attempt=attempt,
                model=model,
                prompt_version=prompt_version,
                schema_version=schema_version,
                status="ok",
                response_id=response_id,
                input_tokens=input_tokens,
                cached_input_tokens=cached_input_tokens,
                output_tokens=output_tokens,
                reasoning_tokens=reasoning_tokens,
                started=started,
                input_hash=input_hash,
                output_hash=_hash_json(parsed),
                error_type=None,
            )
            call_records.append(record)
            self.last_call_telemetry = call_records
            return parsed

        raise AssertionError("schema retry loop must return or raise")

    def _create_provider_response(
        self,
        *,
        model: str,
        prompt: str,
        request_input: str,
        max_output_tokens: int,
        schema_name: str,
        schema: Mapping[str, Any],
    ) -> Any:
        request_options: dict[str, Any] = {}
        if self.request_extra_body:
            request_options["extra_body"] = copy.deepcopy(self.request_extra_body)
        return self._client.responses.create(
            model=model,
            instructions=prompt,
            input=request_input,
            max_output_tokens=max_output_tokens,
            reasoning={"effort": self.reasoning_effort},
            store=False,
            text={
                "format": {
                    "type": "json_schema",
                    "name": schema_name,
                    "strict": True,
                    "schema": schema,
                }
            },
            **request_options,
        )

    def _record_attempt(
        self,
        *,
        call_id: str,
        operation: str,
        attempt: int,
        model: str,
        prompt_version: str,
        schema_version: str,
        status: str,
        response_id: str | None,
        input_tokens: int | None,
        cached_input_tokens: int | None,
        output_tokens: int | None,
        reasoning_tokens: int | None,
        started: float,
        input_hash: str,
        output_hash: str | None,
        error_type: str | None,
    ) -> dict[str, Any]:
        record = AttemptTelemetry(
            call_id=call_id,
            attempt_id=f"{call_id}-a{attempt}",
            operation=operation,
            attempt=attempt,
            model=model,
            prompt_version=prompt_version,
            schema_version=schema_version,
            status=status,
            response_id=response_id,
            input_tokens=input_tokens,
            cached_input_tokens=cached_input_tokens,
            output_tokens=output_tokens,
            reasoning_tokens=reasoning_tokens,
            latency_ms=round((time.monotonic() - started) * 1000, 3),
            input_hash=input_hash,
            output_hash=output_hash,
            error_type=error_type,
        ).as_dict()
        self.telemetry.append(record)
        LOGGER.info("llm attempt %s", {key: value for key, value in record.items() if key != "input_hash"})
        return record


class OpenRouterResponsesAdapter(OpenAIResponsesAdapter):
    """OpenRouter OpenResponses adapter with strict routing controls."""

    provider = "openrouter"

    def __init__(
        self,
        client: Any | None = None,
        *,
        api_key: str | None = None,
        root: Path | str | None = None,
        model: str = DEFAULT_OPENROUTER_MODEL,
        extract_model: str | None = None,
        generate_model: str | None = None,
        timeout_seconds: float = 45.0,
        max_schema_retries: int = 1,
        reasoning_effort: str = "low",
        zdr: bool = True,
        require_parameters: bool = True,
        allow_fallbacks: bool = True,
        provider_only: str | None = None,
        transport: str = "responses",
        base_url: str | None = None,
    ) -> None:
        if transport not in {"responses", "chat_completions"}:
            raise LLMConfigurationError("OPENROUTER_TRANSPORT must be responses or chat_completions")
        if client is None:
            if not api_key:
                raise LLMConfigurationError(
                    "OPENROUTER_API_KEY is required when the openrouter provider is selected"
                )
            try:
                from openai import OpenAI
            except ImportError as exc:
                raise LLMConfigurationError("openai package is required for the openrouter provider") from exc
            client_options: dict[str, Any] = {
                "api_key": api_key,
                "base_url": base_url or OPENROUTER_BASE_URL,
                "timeout": timeout_seconds,
                "max_retries": 0,
            }
            client = OpenAI(**client_options)
        provider_controls: dict[str, Any] = {
            "allow_fallbacks": allow_fallbacks,
            "require_parameters": require_parameters,
            "data_collection": "deny",
        }
        if zdr:
            provider_controls["zdr"] = True
        if provider_only:
            provider_controls["only"] = [provider_only]
        self.zdr = zdr
        self.require_parameters = require_parameters
        self.allow_fallbacks = allow_fallbacks
        self.provider_only = provider_only
        self.transport = transport
        super().__init__(
            client=client,
            root=root,
            model=model,
            extract_model=extract_model,
            generate_model=generate_model,
            timeout_seconds=timeout_seconds,
            max_schema_retries=max_schema_retries,
            reasoning_effort=reasoning_effort,
            request_extra_body={"provider": provider_controls},
            base_url=base_url,
        )

    def _create_provider_response(
        self,
        *,
        model: str,
        prompt: str,
        request_input: str,
        max_output_tokens: int,
        schema_name: str,
        schema: Mapping[str, Any],
    ) -> Any:
        if self.transport == "responses":
            return super()._create_provider_response(
                model=model,
                prompt=prompt,
                request_input=request_input,
                max_output_tokens=max_output_tokens,
                schema_name=schema_name,
                schema=schema,
            )
        extra_body = copy.deepcopy(self.request_extra_body)
        extra_body["reasoning"] = {"effort": self.reasoning_effort, "exclude": True}
        provider_max_output_tokens = 3200 if schema_name == "diagnose_plan_v1" else max_output_tokens
        return self._client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": request_input},
            ],
            max_completion_tokens=provider_max_output_tokens,
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": schema_name,
                    "strict": True,
                    "schema": schema,
                },
            },
            extra_body=extra_body,
        )


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise LLMConfigurationError(f"{name} must be an integer") from exc


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise LLMConfigurationError(f"{name} must be a number") from exc


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise LLMConfigurationError(f"{name} must be a boolean")


def create_llm_adapter(
    provider: str | None = None,
    *,
    root: Path | str | None = None,
    replay_dir: Path | str | None = None,
    client: Any | None = None,
    model: str = DEFAULT_MODEL,
    extract_model: str | None = None,
    generate_model: str | None = None,
    api_key: str | None = None,
    base_url: str | None = None,
    timeout_seconds: float | None = None,
    reasoning_effort: str | None = None,
) -> LLMAdapter:
    """Build the selected replay or live adapter."""

    selected = (provider or os.environ.get("LLM_PROVIDER", "replay")).strip().lower()
    if selected == "replay":
        return ReplayAdapter(replay_dir=replay_dir, root=root)
    if selected not in {"openai", "openrouter"}:
        raise LLMConfigurationError("LLM_PROVIDER must be one of: replay, openai, openrouter")

    environment_key = "OPENAI_API_KEY" if selected == "openai" else "OPENROUTER_API_KEY"
    selected_key = api_key if api_key is not None else os.environ.get(environment_key)
    if client is None and not selected_key:
        raise LLMConfigurationError(f"{environment_key} is required when the selected provider is {selected}")
    adapter_class = OpenAIResponsesAdapter if selected == "openai" else OpenRouterResponsesAdapter
    selected_model = model
    if selected == "openrouter" and model == DEFAULT_MODEL:
        selected_model = DEFAULT_OPENROUTER_MODEL
    adapter_options: dict[str, Any] = {}
    if selected == "openrouter":
        adapter_options = {
            "zdr": _env_bool("OPENROUTER_ZDR", True),
            "require_parameters": _env_bool("OPENROUTER_REQUIRE_PARAMETERS", True),
            "allow_fallbacks": _env_bool("OPENROUTER_ALLOW_FALLBACKS", True),
            "provider_only": os.environ.get("OPENROUTER_PROVIDER_ONLY") or None,
            "transport": os.environ.get("OPENROUTER_TRANSPORT", "chat_completions"),
            "base_url": base_url,
        }
    return adapter_class(
        client=client,
        api_key=selected_key,
        root=root,
        model=selected_model,
        extract_model=extract_model,
        generate_model=generate_model,
        timeout_seconds=(timeout_seconds if timeout_seconds is not None else _env_float("LLM_TIMEOUT_SECONDS", 45.0)),
        max_schema_retries=min(_env_int("LLM_MAX_RETRIES", 1), 1),
        reasoning_effort=reasoning_effort or os.environ.get("LLM_REASONING_EFFORT", "low"),
        **adapter_options,
    )


__all__ = [
    "AttemptTelemetry",
    "DRAFT_PROMPT_VERSION",
    "LLMAdapter",
    "LLMAdapterError",
    "LLMConfigurationError",
    "LLMRequestError",
    "LLMRateLimitError",
    "LLMResponseError",
    "OpenAIResponsesAdapter",
    "OpenRouterResponsesAdapter",
    "ReplayAdapter",
    "ReplayCaseNotFound",
    "SchemaValidationError",
    "create_llm_adapter",
    "validate_json_schema",
]
