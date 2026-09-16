import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from copilot.api import create_app
from copilot.configuration import ConfigurationStore
from copilot.executor import MMIVExecutor
from copilot.llm import ReplayAdapter
from copilot.repository import Repository
from copilot.sap_tools import SapTools


ROOT = Path(__file__).resolve().parents[1]


class BackendContractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        base = Path(self.temp_dir.name)
        self.db = base / "contract.db"
        self.data = base / "data"
        self.app = create_app(
            f"sqlite:///{self.db}",
            knowledge_write_root=base / "knowledge",
            prompt_write_root=base / "prompts",
            data_root=self.data,
        )
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.client.close()
        self.app.state.repository.engine.dispose()
        self.temp_dir.cleanup()

    def test_settings_store_masks_and_persists_key(self) -> None:
        initial = self.client.get("/v1/config/llm")
        self.assertEqual(initial.status_code, 200)
        self.assertEqual(initial.json()["source"], "default")
        self.assertFalse(self.client.get("/v1/health").json()["live_configured"])

        updated = self.client.put(
            "/v1/config/llm",
            json={
                "provider": "openai",
                "model": "gpt-5.6-luna",
                "api_key": "sk-contract-secret-1234",
                "reasoning_effort": "medium",
                "timeout_seconds": 31,
            },
        )
        self.assertEqual(updated.status_code, 200)
        payload = updated.json()
        self.assertEqual(payload["api_key_masked"], "sk-…1234")
        self.assertNotIn("contract-secret", json.dumps(payload))
        self.assertEqual((self.data / "settings/llm.json").stat().st_mode & 0o777, 0o600)
        self.assertIn("contract-secret", (self.data / "settings/llm.json").read_text())
        self.assertTrue(self.client.get("/v1/health").json()["live_configured"])

    def test_live_run_injects_store_key_without_persisting_it_in_run(self) -> None:
        self.client.put(
            "/v1/config/llm",
            json={"provider": "openai", "model": "gpt-5.6-luna", "api_key": "sk-live-contract-9876"},
        )
        captured = {}

        def factory(*args, **kwargs):
            captured.update(kwargs)
            return ReplayAdapter(root=ROOT)

        with patch("copilot.api.create_llm_adapter", side_effect=factory):
            run = self.client.post(
                "/v1/tickets/CH-001/runs",
                json={
                    "pipeline_version": "PIPE-MMIV@4.0",
                    "initiated_by": "Ana Souza",
                    "execution_mode": "live",
                },
            ).json()
        self.assertEqual(captured["api_key"], "sk-live-contract-9876")
        stored = self.client.get(f"/v1/runs/{run['id']}").json()
        self.assertNotIn("live-contract", json.dumps(stored))

    def test_workflow_overlay_and_full_stage_contract(self) -> None:
        detail = self.client.get("/v1/config/workflows/PIPE-MMIV@4.0")
        self.assertEqual(detail.status_code, 200)
        stage = next(item for item in detail.json()["stages"] if item["key"] == "extract_identify")
        self.assertEqual(stage["label"], "Extração e identificação")
        self.assertIsNone(stage["model_binding"])
        self.assertIn("content", stage["prompt"]["versions"][0])

        updated = self.client.put(
            "/v1/config/workflows/PIPE-MMIV@4.0/stages/extract_identify",
            json={
                "parameters": {"max_output_tokens": 321},
                "model_binding": "openai-terra",
                "allowed_tools": [],
                "edited_by": "Ana Souza",
                "change_note": "Ajuste de limite",
            },
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["parameters"]["max_output_tokens"], 321)
        self.assertEqual(updated.json()["model_binding"], "openai-terra")
        self.assertTrue((self.data / "workflows/PIPE-MMIV@4.0.json").exists())

        completeness = next(
            item
            for item in self.client.get("/v1/config/workflows/PIPE-MMIV@4.0").json()["stages"]
            if item["key"] == "completeness"
        )
        self.assertEqual(completeness["parameters"]["identifier_requirement"], "contextual")
        self.assertEqual(completeness["parameters"]["max_question_rounds"], 2)

    def test_tool_stage_allowlist_is_enforced_by_executor(self) -> None:
        updated = self.client.put(
            "/v1/config/workflows/PIPE-MMIV@4.0/stages/sap_read",
            json={
                "parameters": {},
                "allowed_tools": ["get_purchase_order"],
                "edited_by": "Ana Souza",
                "change_note": "Restringe leitura para teste",
            },
        )
        self.assertEqual(updated.status_code, 200)
        run = self.client.post(
            "/v1/tickets/CH-001/runs",
            json={
                "pipeline_version": "PIPE-MMIV@4.0",
                "initiated_by": "Ana Souza",
                "execution_mode": "replay",
            },
        ).json()
        trace = self.client.get(f"/v1/runs/{run['id']}/trace").json()
        self.assertEqual({item["tool_name"] for item in trace["tool_calls"]}, {"get_purchase_order"})

    def test_editable_integrations_and_sap_systems_are_overlays(self) -> None:
        integration = self.client.put(
            "/v1/config/integrations/servicenow-orion",
            json={"endpoint_url": "https://example.invalid/hook", "secret": "top-secret"},
        )
        self.assertEqual(integration.status_code, 200)
        item = integration.json()
        self.assertTrue(item["secret_set"])
        self.assertNotIn("top-secret", json.dumps(item))
        self.assertEqual(item["runtime_note"], "webhook simulado nesta PoC; sem chamada externa")

        sap = self.client.put(
            "/v1/config/sap-systems/orion",
            json={"status": "read_only_pending", "credential_ref": "vault/demo"},
        )
        self.assertEqual(sap.status_code, 200)
        self.assertEqual(sap.json()["status"], "read_only_pending")

    def test_tool_catalog_has_runtime_and_real_functions(self) -> None:
        tools = self.client.get("/v1/config/tools").json()["tools"]
        for item in tools:
            self.assertEqual(item["runtime"]["language"], "python")
            self.assertFalse(item["runtime"]["sandbox"])
            self.assertTrue(hasattr(SapTools, item["function"]))

    def test_guardrails_expose_assistant_evidence_action_and_supervisors(self) -> None:
        payload = self.client.get("/v1/config/guardrails").json()
        self.assertEqual(payload["assistant"]["name"], "Assistente SAP MM-IV")
        self.assertEqual(payload["assistant"]["generation"]["temperature"], 0.3)
        self.assertEqual(payload["assistant"]["generation"]["draft_token_limit"], 1800)
        evidence = next(rule for rule in payload["rules"] if rule["id"] == "evidence-coverage")
        self.assertEqual(evidence["max_reevaluations"], 1)
        self.assertIn("human_validation", evidence["available_actions"])
        destinations = {item["destination"] for item in payload["supervisors"]}
        self.assertTrue({"SAP-MM-IV-N2", "Almoxarifado", "IAM-GRC", "Compras", "Contas a Pagar"} <= destinations)

    def test_messages_are_database_records_and_reach_llm_source(self) -> None:
        initial = self.client.get("/v1/tickets/CH-001").json()["channel_record"]
        response = self.client.post(
            "/v1/tickets/CH-001/messages",
            json={
                "author": "Marina Costa",
                "role": "requester",
                "visibility": "public",
                "body": "Segue o comprovante complementar.",
                "attachments": [
                    {
                        "name": "comprovante.txt",
                        "mime_type": "text/plain",
                        "size_bytes": 14,
                        "extracted_text": "Documento complementar do pedido 4500012345.",
                    }
                ],
            },
        )
        self.assertEqual(response.status_code, 201)
        detail = self.client.get("/v1/tickets/CH-001").json()
        self.assertEqual(len(detail["channel_record"]["messages"]), len(initial["messages"]) + 1)
        self.assertEqual(len(detail["channel_record"]["attachments"]), len(initial["attachments"]) + 1)
        created_message_id = response.json()["message"]["id"]
        created_attachment_id = response.json()["attachments"][0]["id"]
        created_attachment = next(
            item
            for item in detail["channel_record"]["attachments"]
            if item["id"] == created_attachment_id
        )
        created_message = next(
            item
            for item in detail["channel"]["messages"]
            if item["message_id"] == created_message_id
        )
        self.assertEqual(created_attachment["message_id"], created_message_id)
        self.assertIn("extracted_text", created_attachment)
        self.assertEqual(created_message["visibility"], "public")
        self.assertEqual(created_message["attachments_ids"], [created_attachment_id])
        run = self.client.post(
            "/v1/tickets/CH-001/runs",
            json={
                "pipeline_version": "PIPE-MMIV@4.0",
                "initiated_by": "Ana Souza",
                "execution_mode": "replay",
            },
        ).json()
        trace = self.client.get(f"/v1/runs/{run['id']}/trace").json()
        extract_input = next(item for item in trace["stages"] if item["stage_key"] == "extract_identify")["input_summary_json"]
        self.assertIn("comprovante complementar", json.dumps(extract_input, ensure_ascii=False))
        self.assertIn("Documento complementar", json.dumps(extract_input, ensure_ascii=False))

    def test_channel_seed_is_idempotent(self) -> None:
        repository = self.app.state.repository
        before = repository.engine.connect().execute(text("SELECT COUNT(*) FROM ticket_messages")).scalar_one()
        attachments_before = repository.engine.connect().execute(text("SELECT COUNT(*) FROM ticket_attachments")).scalar_one()
        repository.initialize()
        after = repository.engine.connect().execute(text("SELECT COUNT(*) FROM ticket_messages")).scalar_one()
        attachments_after = repository.engine.connect().execute(text("SELECT COUNT(*) FROM ticket_attachments")).scalar_one()
        self.assertEqual(before, after)
        self.assertEqual(attachments_before, attachments_after)
        names = {column["name"] for column in inspect(self.app.state.repository.engine).get_columns("ticket_messages")}
        self.assertIn("body", names)

    def test_channel_visibility_is_preserved_from_fixtures(self) -> None:
        messages = self.client.get("/v1/tickets/CH-002").json()["channel_record"]["messages"]
        visibility = {item["message_id"]: item["visibility"] for item in messages}
        self.assertEqual(visibility["CH-002-MSG-004"], "internal")
        self.assertEqual(visibility["CH-002-MSG-006"], "public")

    def test_trace_has_stage_summaries_and_explicit_retrieval_sources(self) -> None:
        run = self.client.post(
            "/v1/tickets/CH-001/runs",
            json={
                "pipeline_version": "PIPE-MMIV@4.0",
                "initiated_by": "Ana Souza",
                "execution_mode": "replay",
            },
        ).json()
        completed = self.client.get(f"/v1/runs/{run['id']}").json()
        retrieval = completed["result_json"]["retrieval"]
        self.assertIn("kedb_exact", retrieval)
        self.assertTrue(retrieval["candidates"])
        self.assertTrue(any(item["used"] for item in retrieval["candidates"]))
        self.assertTrue(completed["result_json"]["sources_used"])
        trace = self.client.get(f"/v1/runs/{run['id']}/trace").json()
        self.assertIn("sources_index", trace)
        self.assertTrue(trace["stages"][0]["input_summary_json"])
        self.assertTrue(trace["retrieval"][0]["method"])

    def test_complementary_evidence_is_generic_not_ticket_specific(self) -> None:
        draft = {"fatos": [], "hipoteses": [], "verificacoes": [], "fontes": []}
        updated, evidence = MMIVExecutor._incorporate_human_context(
            "RUN-TEST",
            {
                "ticket_id": "CH-001",
                "attachments": [
                    {
                        "name": "evidencia.txt",
                        "origin": "API",
                        "extracted_text": "Evidência do caso.",
                    }
                ],
            },
            draft,
            {"invoice_doc": "5105600123"},
            {},
        )
        self.assertEqual(evidence[0]["source_id"], "HUMAN-RUN-TEST")
        self.assertEqual(updated["fontes"][-1]["id"], "HUMAN-RUN-TEST")


if __name__ == "__main__":
    unittest.main()
