from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Mapping

from .workflow import WorkflowDefinition


LLM_PROVIDERS = {"openai", "openrouter", "replay"}
LLM_REASONING_EFFORTS = {"low", "medium", "high"}
LLM_DEFAULTS = {
    "provider": "openai",
    "model": "gpt-5.6-luna",
    "base_url": None,
    "reasoning_effort": "low",
    "timeout_seconds": 45,
}
MODEL_DEFAULTS = {
    "openai": "gpt-5.6-luna",
    "openrouter": "openai/gpt-5.6-luna",
    "replay": "recorded:mmiv-v1",
}

WORKFLOW_STAGE_LABELS = {
    "preflight": ("Pré-validação", "Verifica segurança e dados sensíveis antes do fluxo."),
    "extract_identify": ("Extração e identificação", "Estrutura o relato e identifica o processo MM-IV."),
    "completeness": ("Completude", "Confere os dados necessários para continuar."),
    "retrieve": ("Recuperação", "Busca documentos elegíveis na base MM-IV."),
    "sap_read": ("Leitura SAP", "Consulta somente dados sintéticos de leitura."),
    "diagnose_plan": ("Diagnóstico e plano", "Organiza fatos, hipóteses e verificações."),
    "evidence": ("Validação de evidências", "Remove afirmações sem fonte elegível."),
    "policy": ("Política de atendimento", "Aplica as regras de encaminhamento e validação."),
    "output": ("Saída", "Monta a resposta e o registro do atendimento."),
    "guardrail": ("Pré-validação", "Verifica segurança antes do roteamento."),
    "match_route_rules": ("Regras de roteamento", "Aplica as regras de direcionamento."),
    "dealer": ("Triagem", "Classifica a origem do chamado."),
    "dispatch": ("Despacho", "Registra o direcionamento da integração."),
    "human_triage": ("Triagem humana", "Encaminha o caso para atendimento humano."),
    "blocked": ("Bloqueio", "Registra a interrupção por regra de segurança."),
}


def _atomic_json(path: Path, payload: Mapping[str, Any], *, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
        temporary = Path(handle.name)
    if mode is not None:
        os.chmod(temporary, mode)
    os.replace(temporary, path)
    if mode is not None:
        os.chmod(path, mode)


def mask_secret(value: str | None) -> str | None:
    if not value:
        return None
    if len(value) <= 4:
        return "••••"
    prefix = "sk-" if value.startswith("sk-") else value[:2]
    return f"{prefix}…{value[-4:]}"


class LLMSettingsStore:
    """Resolve LLM settings with a local, permission-restricted override file."""

    def __init__(self, data_root: Path) -> None:
        self.data_root = Path(data_root)
        self.path = self.data_root / "settings" / "llm.json"

    def _read_raw(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("Não foi possível ler a configuração de LLM.") from exc
        if not isinstance(payload, dict):
            raise ValueError("A configuração de LLM deve ser um objeto JSON.")
        return payload

    def resolve(self, *, include_secret: bool = False) -> dict[str, Any]:
        stored = self._read_raw()
        provider = self._value(stored, "provider", "LLM_PROVIDER", LLM_DEFAULTS["provider"])
        provider = str(provider).strip().lower()
        if provider not in LLM_PROVIDERS:
            raise ValueError("provider deve ser openai, openrouter ou replay")
        default_model = MODEL_DEFAULTS[provider]
        model = self._value(stored, "model", "LLM_MODEL", default_model)
        base_url = self._value(stored, "base_url", "LLM_BASE_URL", None)
        reasoning_effort = str(
            self._value(stored, "reasoning_effort", "LLM_REASONING_EFFORT", LLM_DEFAULTS["reasoning_effort"])
        ).strip().lower()
        if reasoning_effort not in LLM_REASONING_EFFORTS:
            raise ValueError("reasoning_effort deve ser low, medium ou high")
        timeout_seconds = self._int_value(
            stored, "timeout_seconds", "LLM_TIMEOUT_SECONDS", LLM_DEFAULTS["timeout_seconds"]
        )
        if not 1 <= timeout_seconds <= 300:
            raise ValueError("timeout_seconds deve estar entre 1 e 300")

        environment_key = "OPENAI_API_KEY" if provider == "openai" else "OPENROUTER_API_KEY"
        if "api_key" in stored:
            api_key = stored.get("api_key")
        else:
            api_key = os.environ.get(environment_key) if provider != "replay" else None
        environment_keys = {
            "LLM_PROVIDER",
            "LLM_MODEL",
            "LLM_BASE_URL",
            "LLM_REASONING_EFFORT",
            "LLM_TIMEOUT_SECONDS",
            environment_key,
        }
        source = "settings" if stored else "environment" if any(key in os.environ for key in environment_keys) else "default"
        result = {
            "provider": provider,
            "model": str(model),
            "base_url": str(base_url) if base_url else None,
            "api_key_masked": mask_secret(api_key if isinstance(api_key, str) else None),
            "api_key_set": bool(api_key),
            "reasoning_effort": reasoning_effort,
            "timeout_seconds": timeout_seconds,
            "source": source,
            "updated_at": stored.get("updated_at"),
        }
        if include_secret:
            result["api_key"] = api_key if isinstance(api_key, str) and api_key else None
        return result

    @staticmethod
    def _value(stored: Mapping[str, Any], key: str, environment_key: str, default: Any) -> Any:
        if key in stored:
            return stored[key]
        return os.environ.get(environment_key, default)

    @staticmethod
    def _int_value(stored: Mapping[str, Any], key: str, environment_key: str, default: int) -> int:
        value = LLMSettingsStore._value(stored, key, environment_key, default)
        try:
            return int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError("timeout_seconds deve ser um número inteiro") from exc

    def update(self, values: Mapping[str, Any]) -> dict[str, Any]:
        current = self._read_raw()
        next_values = dict(current)
        for key in ("provider", "model", "reasoning_effort", "timeout_seconds"):
            if key in values and values[key] is not None:
                next_values[key] = values[key]
        if "base_url" in values:
            next_values["base_url"] = values["base_url"]
        if "api_key" in values:
            api_key = values["api_key"]
            if api_key is None:
                next_values["api_key"] = None
            elif isinstance(api_key, str) and api_key.strip():
                next_values["api_key"] = api_key.strip()
        next_values["updated_at"] = datetime.now(UTC).isoformat()
        candidate = self._resolve_payload(next_values)
        _atomic_json(self.path, next_values, mode=0o600)
        return candidate

    def _resolve_payload(self, stored: Mapping[str, Any]) -> dict[str, Any]:
        provider = str(stored.get("provider", LLM_DEFAULTS["provider"])).strip().lower()
        if provider not in LLM_PROVIDERS:
            raise ValueError("provider deve ser openai, openrouter ou replay")
        model = stored.get("model", MODEL_DEFAULTS[provider])
        effort = str(stored.get("reasoning_effort", LLM_DEFAULTS["reasoning_effort"])).strip().lower()
        if effort not in LLM_REASONING_EFFORTS:
            raise ValueError("reasoning_effort deve ser low, medium ou high")
        try:
            timeout = int(stored.get("timeout_seconds", LLM_DEFAULTS["timeout_seconds"]))
        except (TypeError, ValueError) as exc:
            raise ValueError("timeout_seconds deve ser um número inteiro") from exc
        if not 1 <= timeout <= 300:
            raise ValueError("timeout_seconds deve estar entre 1 e 300")
        environment_key = "OPENAI_API_KEY" if provider == "openai" else "OPENROUTER_API_KEY"
        api_key = stored["api_key"] if "api_key" in stored else os.environ.get(environment_key)
        return {
            "provider": provider,
            "model": str(model),
            "base_url": stored.get("base_url"),
            "api_key_masked": mask_secret(api_key if isinstance(api_key, str) else None),
            "api_key_set": bool(api_key),
            "reasoning_effort": effort,
            "timeout_seconds": timeout,
            "source": "settings",
            "updated_at": stored.get("updated_at"),
        }


class ConfigurationStore:
    def __init__(self, root: Path, data_root: Path | None = None) -> None:
        self.root = Path(root)
        self.data_root = Path(data_root) if data_root is not None else self.root.parent / "data"
        self.llm = LLMSettingsStore(self.data_root)

    def integrations(self) -> dict[str, Any]:
        payload = self._read("integrations/demo.json")
        entries = []
        for base in payload.get("integrations", []):
            item = dict(base)
            item.update(self._read_optional(self.data_root / "integrations" / f"{item['id']}.json"))
            item.update(
                {
                    "endpoint_url": item.get("endpoint_url"),
                    "secret_set": bool(item.get("secret_set", False)),
                    "secret_masked": item.get("secret_masked"),
                    "runtime_note": "webhook simulado nesta PoC; sem chamada externa",
                }
            )
            entries.append(item)
        return payload | {"integrations": entries}

    def update_integration(self, integration_id: str, values: Mapping[str, Any]) -> dict[str, Any]:
        current = next(
            (item for item in self.integrations().get("integrations", []) if item.get("id") == integration_id),
            None,
        )
        if current is None:
            raise LookupError("Integração não encontrada")
        editable_keys = {
            "display_name", "capture", "start_policy", "runtime_mode", "automation_outcome",
            "pipeline_version", "status", "endpoint_url",
        }
        overlay = dict(self._read_optional(self.data_root / "integrations" / f"{integration_id}.json"))
        overlay.update({key: value for key, value in values.items() if key in editable_keys})
        if "secret" in values:
            secret = values.get("secret")
            if secret is None:
                overlay.update({"secret_set": False, "secret_masked": None})
            elif isinstance(secret, str) and secret.strip():
                overlay.update({"secret_set": True, "secret_masked": mask_secret(secret.strip())})
        _atomic_json(self.data_root / "integrations" / f"{integration_id}.json", overlay)
        return next(item for item in self.integrations()["integrations"] if item["id"] == integration_id)

    def rag_presets(self) -> dict[str, Any]:
        return self._read("rag/presets.json")

    def model_catalog(self) -> dict[str, Any]:
        return self._read("models/catalog.json")

    def tool_catalog(self) -> dict[str, Any]:
        return self._read("tools/catalog.json")

    def guardrails(self) -> dict[str, Any]:
        return self._read("guardrails/default.json")

    def sap_systems(self) -> dict[str, Any]:
        payload = self._read("sap/systems.json")
        entries = []
        for base in payload.get("connections", []):
            item = dict(base)
            item.update(self._read_optional(self.data_root / "sap-systems" / f"{item['client_id']}.json"))
            entries.append(item)
        return payload | {"connections": entries}

    def update_sap_system(self, client_id: str, values: Mapping[str, Any]) -> dict[str, Any]:
        current = next(
            (item for item in self.sap_systems().get("connections", []) if item.get("client_id") == client_id),
            None,
        )
        if current is None:
            raise LookupError("Sistema SAP não encontrado")
        editable_keys = {"sap_system_id", "tenant_id", "destination_ref", "access_mode", "status", "credential_ref"}
        overlay = dict(self._read_optional(self.data_root / "sap-systems" / f"{client_id}.json"))
        overlay.update({key: value for key, value in values.items() if key in editable_keys})
        _atomic_json(self.data_root / "sap-systems" / f"{client_id}.json", overlay)
        return next(item for item in self.sap_systems()["connections"] if item["client_id"] == client_id)

    def workflows(self) -> list[dict[str, Any]]:
        result = []
        for path in sorted((self.root / "workflows").glob("*.json")):
            payload = json.loads(path.read_text(encoding="utf-8"))
            workflow = self.workflow(payload["workflow_version"])
            result.append(
                {
                    "workflow_version": workflow.version,
                    "entry_stage": workflow.entry_stage,
                    "stage_count": workflow.stage_count,
                    "metadata": workflow.metadata,
                    "stages": [{"key": stage.key, "kind": stage.kind.value} for stage in workflow.stages],
                }
            )
        return result

    def workflow_payload(self, version: str) -> dict[str, Any]:
        base_path = self._workflow_path(version)
        payload = json.loads(base_path.read_text(encoding="utf-8"))
        overlay = self._read_optional(self.data_root / "workflows" / f"{version}.json")
        for stage_key, changes in (overlay.get("stages") or {}).items():
            target = next((stage for stage in payload.get("stages", []) if stage.get("key") == stage_key), None)
            if target is not None and isinstance(changes, dict):
                target.update(changes)
        WorkflowDefinition.from_dict(payload)
        return payload

    def workflow(self, version: str, *, require_published: bool = False) -> WorkflowDefinition:
        workflow = WorkflowDefinition.from_dict(self.workflow_payload(version))
        if require_published and workflow.metadata.get("status") != "published":
            raise PermissionError(f"workflow is not published: {version}")
        return workflow

    def update_workflow_stage(self, version: str, stage_key: str, changes: Mapping[str, Any]) -> WorkflowDefinition:
        payload = self.workflow_payload(version)
        stage = next((item for item in payload["stages"] if item.get("key") == stage_key), None)
        if stage is None:
            raise LookupError("Etapa não encontrada")
        if "kind" in changes and changes["kind"] != stage["kind"]:
            raise ValueError("kind da etapa não pode ser alterado")
        candidate = dict(payload)
        candidate["stages"] = [dict(item) for item in payload["stages"]]
        candidate_stage = next(item for item in candidate["stages"] if item["key"] == stage_key)
        for key, value in changes.items():
            if key == "kind":
                continue
            if key == "parameters" and isinstance(value, Mapping):
                candidate_stage[key] = dict(candidate_stage.get(key) or {}) | dict(value)
            elif key == "parameters" and value is None:
                candidate_stage[key] = {}
            else:
                candidate_stage[key] = value
        WorkflowDefinition.from_dict(candidate)
        overlay = self._read_optional(self.data_root / "workflows" / f"{version}.json")
        stage_overlay = dict(overlay.get("stages", {}).get(stage_key, {}))
        for key, value in changes.items():
            if key == "kind":
                continue
            if key == "parameters" and isinstance(value, Mapping):
                stage_overlay[key] = dict(candidate_stage.get(key) or {})
            elif key == "parameters" and value is None:
                stage_overlay[key] = {}
            else:
                stage_overlay[key] = value
        overlay["workflow_version"] = version
        overlay.setdefault("stages", {})[stage_key] = stage_overlay
        _atomic_json(self.data_root / "workflows" / f"{version}.json", overlay)
        return WorkflowDefinition.from_dict(candidate)

    def _workflow_path(self, version: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_.@-]+", version):
            raise LookupError(f"unknown workflow version: {version}")
        matches = []
        for path in sorted((self.root / "workflows").glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                continue
            if payload.get("workflow_version") == version:
                matches.append(path)
        if not matches:
            raise LookupError(f"unknown workflow version: {version}")
        if len(matches) > 1:
            raise ValueError(f"duplicate workflow version: {version}")
        return matches[0]

    @staticmethod
    def _read_optional(path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError("Arquivo de configuração inválido") from exc
        return value if isinstance(value, dict) else {}

    def _read(self, relative_path: str) -> dict[str, Any]:
        return json.loads((self.root / relative_path).read_text(encoding="utf-8"))


__all__ = [
    "ConfigurationStore",
    "LLM_DEFAULTS",
    "LLM_PROVIDERS",
    "LLM_REASONING_EFFORTS",
    "LLMSettingsStore",
    "MODEL_DEFAULTS",
    "WORKFLOW_STAGE_LABELS",
    "mask_secret",
]
