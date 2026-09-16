import json
import tempfile
import unittest
import warnings
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

warnings.filterwarnings("ignore", message="Using `httpx` with `starlette.testclient` is deprecated.*")

from fastapi.testclient import TestClient

from copilot.api import create_app


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        database_path = Path(self.temp_dir.name) / "test.db"
        self.knowledge_root = Path(self.temp_dir.name) / "knowledge"
        self.prompt_root = Path(self.temp_dir.name) / "prompts"
        self.curator_headers = {"X-Operator-Role": "curator"}
        self.client = TestClient(
            create_app(
                f"sqlite:///{database_path}",
                knowledge_write_root=self.knowledge_root,
                prompt_write_root=self.prompt_root,
                data_root=Path(self.temp_dir.name) / "data",
            )
        )

    def tearDown(self) -> None:
        self.client.close()
        self.client.app.state.repository.engine.dispose()
        self.temp_dir.cleanup()

    def test_health_declares_live_mode(self) -> None:
        response = self.client.get("/v1/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertEqual(response.json()["execution_mode"], "live")
        self.assertIn(response.json()["live_provider"], {"openai", "openrouter"})

    def test_root_redirects_to_prototype(self) -> None:
        response = self.client.get("/", follow_redirects=False)
        self.assertEqual(response.status_code, 307)
        self.assertEqual(response.headers["location"], "/prototype/copiloto-sap.html")
        deep_link = self.client.get("/?ticket=CH-008", follow_redirects=False)
        self.assertEqual(deep_link.headers["location"], "/prototype/copiloto-sap.html?ticket=CH-008")

    def test_lists_tickets_with_distinct_sources(self) -> None:
        response = self.client.get("/v1/tickets")
        self.assertEqual(response.status_code, 200)
        tickets = response.json()
        sources = {ticket["source_platform"] for ticket in tickets}
        self.assertEqual(sources, {"servicenow", "jira_sm", "email"})
        self.assertTrue(all(ticket["visible_state_label"] for ticket in tickets))
        self.assertEqual(
            {ticket["id"]: ticket["visible_state_label"] for ticket in tickets}["CH-009"],
            "Roteado",
        )

        detail = self.client.get("/v1/tickets/CH-001").json()
        self.assertEqual(detail["input"]["ticket_id"], "CH-001")
        self.assertIn("5105600123", detail["input"]["requester_text"])
        self.assertEqual(detail["visible_state"], "resolved")
        self.assertNotIn("extraction", detail["input"])
        self.assertNotIn("tool_requests", detail["input"])
        self.assertEqual(detail["sap_context"]["status"], "fixture_demo")
        service_now_finance = self.client.get("/v1/tickets/CH-003").json()
        self.assertEqual(service_now_finance["source_platform"], "servicenow")
        self.assertEqual(service_now_finance["channel_record"]["channel_label"], "ServiceNow")
        self.assertEqual(service_now_finance["sap_context"]["integration_id"], "servicenow-finance")
        without_access = self.client.get("/v1/tickets/CH-008").json()
        self.assertEqual(without_access["sap_context"]["status"], "no_access")
        self.assertIsNone(without_access["sap_context"]["sap_system_id"])
        self.assertEqual(without_access["channel_record"]["channel_label"], "E-mail")
        self.assertEqual(len(without_access["channel_record"]["messages"]), 3)
        self.assertEqual(
            without_access["channel_record"]["attachments"][0]["name"],
            "evidencia-fatura.txt",
        )
        self.assertEqual(without_access["classification_label"], "Dentro do recorte MM-IV")

    def test_reading_all_ticket_details_does_not_change_visible_states(self) -> None:
        before = {
            ticket["id"]: ticket["visible_state_label"]
            for ticket in self.client.get("/v1/tickets").json()
        }
        details = {
            ticket_id: self.client.get(f"/v1/tickets/{ticket_id}").json()
            for ticket_id in before
        }
        after = {
            ticket["id"]: ticket["visible_state_label"]
            for ticket in self.client.get("/v1/tickets").json()
        }
        self.assertEqual(after, before)
        self.assertTrue(
            all(details[ticket_id]["visible_state_label"] == label for ticket_id, label in before.items())
        )
        self.assertEqual(details["CH-003"]["destination"], "Almoxarifado-MM")
        self.assertEqual(details["CH-005"]["destination"], "IAM-GRC")
        self.assertEqual(details["CH-009"]["destination"], "Compras")

    def test_searches_knowledge_with_fts5(self) -> None:
        response = self.client.get("/v1/knowledge/documents", params={"q": "desvio preço"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("KB-IV-003", {document["id"] for document in response.json()})

        all_documents = self.client.get("/v1/knowledge/documents").json()
        self.assertEqual(len(all_documents), 16)
        by_id = {document["id"]: document for document in all_documents}
        self.assertEqual(by_id["FC-0001"]["preset"], "kedb-cause-card@1")
        self.assertNotEqual(by_id["FC-0001"]["sha256"], by_id["KB-IV-003"]["sha256"])
        self.assertNotIn("KB-E2E-TEST-VERITY", by_id)

    def test_exposes_versioned_integrations_and_workflows(self) -> None:
        integrations = self.client.get("/v1/config/integrations")
        self.assertEqual(integrations.status_code, 200)
        self.assertEqual(len(integrations.json()["integrations"]), 4)
        sap_systems = self.client.get("/v1/config/sap-systems")
        self.assertEqual(sap_systems.status_code, 200)
        self.assertEqual(len(sap_systems.json()["connections"]), 4)

        workflows = self.client.get("/v1/config/workflows")
        self.assertEqual(workflows.status_code, 200)
        versions = {workflow["workflow_version"] for workflow in workflows.json()}
        self.assertEqual(versions, {"DEALER-SAP@1.0", "PIPE-MMIV@4.0"})
        mmiv = next(item for item in workflows.json() if item["workflow_version"] == "PIPE-MMIV@4.0")
        self.assertEqual(mmiv["stages"][0], {"key": "preflight", "kind": "CODE"})

        prompts = self.client.get("/v1/config/prompts")
        self.assertEqual(prompts.status_code, 200)
        self.assertEqual(
            {item["stage_key"] for item in prompts.json()},
            {"extract_identify", "diagnose_plan"},
        )
        self.assertNotIn("nota-operador-ams", json.dumps(prompts.json()))
        tools = self.client.get("/v1/config/tools").json()["tools"]
        self.assertTrue(all(item["allowed_stages"] == ["sap_read"] for item in tools))

    def test_admin_creates_and_lists_new_prompt_versions(self) -> None:
        prompts = self.client.get("/v1/config/prompts").json()
        original = next(item for item in prompts if item["id"] == "diagnose-plan@1.0.0")
        self.assertTrue(original["active"])

        payload = {
            "content": original["content"] + "\n- Linha de manutenção criada pelo teste.\n",
            "edited_by": "Pedro",
            "change_note": "Ajusta uma instrução da demonstração",
        }
        created = self.client.post("/v1/config/prompts/diagnose-plan/versions", json=payload)

        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["id"], "diagnose-plan@1.0.1")
        self.assertTrue(created.json()["active"])
        self.assertNotEqual(created.json()["sha256"], original["sha256"])
        self.assertIn("diagnose-plan@1.0.1", created.json()["content"])
        self.assertNotIn("diagnose-plan@1.0.0", created.json()["content"])
        self.assertTrue((self.prompt_root / "diagnose-plan.v1.0.1.md").exists())

        versions = self.client.get("/v1/config/prompts").json()
        diagnose_versions = [item for item in versions if item["name"] == "diagnose-plan"]
        self.assertEqual([item["version"] for item in diagnose_versions], ["1.0.1", "1.0.0"])
        self.assertEqual([item["active"] for item in diagnose_versions], [True, False])

        payload["content"] = "Use secret sk-not-allowed-1234567890 in the prompt." * 5
        rejected = self.client.post("/v1/config/prompts/diagnose-plan/versions", json=payload)
        self.assertEqual(rejected.status_code, 422)

        payload["content"] = "Nunca registre password=review-fake-value-1234567890 em prompts." * 5
        rejected_assignment = self.client.post(
            "/v1/config/prompts/diagnose-plan/versions", json=payload
        )
        self.assertEqual(rejected_assignment.status_code, 422)

        bad_llm_url = self.client.put(
            "/v1/config/llm",
            json={
                "provider": "openai",
                "model": "gpt-5.6-luna",
                "base_url": "https://user:password123@example.invalid/v1",
            },
        )
        self.assertEqual(bad_llm_url.status_code, 422)

        bad_endpoint = self.client.put(
            "/v1/config/integrations/servicenow-orion",
            json={"endpoint_url": "https://user:password123@example.invalid/hook"},
        )
        self.assertEqual(bad_endpoint.status_code, 422)

    def test_curator_creates_updates_and_reindexes_markdown_document(self) -> None:
        payload = {
            "id": "KB-LOCAL-001",
            "title": "Checklist interno de conferência",
            "body": "Documento fornecido pelo curador para orientar uma conferência sem prescrever escrita no SAP.",
            "process": "MM-IV",
            "group": "Runbooks internos",
            "transactions": ["MIRO"],
            "release": "não confirmado",
            "status": "draft",
            "preset": "runbook_markdown",
            "owner": "Ana Souza",
            "sources": [],
        }
        created = self.client.post(
            "/v1/knowledge/documents", json=payload, headers=self.curator_headers
        )
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.json()["version"], 1)
        self.assertEqual(created.json()["engine"], "sqlite_fts5")
        self.assertTrue((self.knowledge_root / "KB-LOCAL-001.md").exists())

        found = self.client.get("/v1/knowledge/documents", params={"q": "checklist conferência"})
        self.assertIn("KB-LOCAL-001", {item["id"] for item in found.json()})

        payload["body"] += " A segunda versão registra a revisão humana."
        payload["status"] = "review"
        updated = self.client.put(
            "/v1/knowledge/documents/KB-LOCAL-001",
            json=payload,
            headers=self.curator_headers,
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["version"], 2)

        reindexed = self.client.post("/v1/knowledge/reindex", headers=self.curator_headers)
        self.assertEqual(reindexed.json()["status"], "reindexed")
        self.assertEqual(reindexed.json()["document_count"], 17)

    def test_curator_cannot_create_active_kedb_or_overwrite_an_id(self) -> None:
        unsafe = {
            "id": "FC-9999",
            "title": "Ficha automática",
            "body": "Conteúdo que não pode entrar diretamente como ficha ativa sem governança humana.",
            "owner": "Ana Souza",
            "status": "review",
        }
        self.assertEqual(
            self.client.post(
                "/v1/knowledge/documents", json=unsafe, headers=self.curator_headers
            ).status_code,
            422,
        )

        duplicate = unsafe | {"id": "KB-IV-003"}
        self.assertEqual(
            self.client.post(
                "/v1/knowledge/documents", json=duplicate, headers=self.curator_headers
            ).status_code,
            409,
        )

    def test_only_curator_can_publish_complete_cause_card(self) -> None:
        document = next(
            item
            for item in self.client.get("/v1/knowledge/documents").json()
            if item["id"] == "FC-0001"
        )
        payload = {
            "id": document["id"],
            "title": document["title"],
            "body": document["body"],
            "process": document["process"],
            "group": document["group"],
            "transactions": document["transactions"],
            "release": "fixture-release-confirmed",
            "status": "published",
            "preset": "kedb_entry",
            "owner": document["owner"],
            "sources": document["sources"],
            "kedb_key": {
                "transaction": "MIRO",
                "canonical_symptom": "invoice_price_variance_block",
                "release": "fixture-release-confirmed",
                "discriminators": {
                    "currency": "BRL",
                    "tolerance_key": "fixture-key-confirmed",
                    "order_type": "standard",
                    "gr_based_iv": "yes",
                    "goods_receipt_status": "complete",
                    "organizational_scope": "fixture-scope-confirmed",
                },
            },
        }
        denied = self.client.put("/v1/knowledge/documents/FC-0001", json=payload)
        self.assertEqual(denied.status_code, 403)

        published = self.client.put(
            "/v1/knowledge/documents/FC-0001",
            json=payload,
            headers=self.curator_headers,
        )
        self.assertEqual(published.status_code, 200)
        updated = next(
            item
            for item in self.client.get("/v1/knowledge/documents").json()
            if item["id"] == "FC-0001"
        )
        self.assertEqual(updated["status"], "published")

        payload["kedb_key"]["discriminators"]["tolerance_key"] = "[VERIFICAR]"
        incomplete = self.client.put(
            "/v1/knowledge/documents/FC-0001",
            json=payload,
            headers=self.curator_headers,
        )
        self.assertEqual(incomplete.status_code, 422)

    def test_manual_run_is_persisted_under_ticket(self) -> None:
        created = self.client.post(
            "/v1/tickets/CH-001/runs",
            json={
                "pipeline_version": "PIPE-MMIV@4.0",
                "initiated_by": "Ana Souza",
                "execution_mode": "replay",
            },
        )
        self.assertEqual(created.status_code, 202)
        self.assertEqual(created.json()["trigger"], "manual")
        self.assertEqual(created.json()["execution_mode"], "replay")
        self.assertEqual(created.json()["status"], "queued")

        completed = self.client.get(f"/v1/runs/{created.json()['id']}").json()
        self.assertEqual(completed["status"], "completed")
        self.assertEqual(completed["decision_json"]["rule"], "R6")

        ticket = self.client.get("/v1/tickets/CH-001")
        self.assertEqual(ticket.status_code, 200)
        self.assertEqual(ticket.json()["runs"][0]["id"], created.json()["id"])

        run = self.client.get(f"/v1/runs/{created.json()['id']}")
        self.assertEqual(run.status_code, 200)
        self.assertEqual(run.json()["trace_id"], created.json()["trace_id"])

        trace = self.client.get(f"/v1/runs/{created.json()['id']}/trace")
        self.assertEqual(trace.status_code, 200)
        self.assertEqual(trace.json()["audit_events"][0]["event_type"], "run.created")

        audit = self.client.get("/v1/audit.jsonl", params={"ticket_id": "CH-001"})
        self.assertEqual(audit.status_code, 200)
        self.assertEqual(audit.headers["content-type"], "application/x-ndjson")
        self.assertIn(created.json()["id"], audit.text)

    def test_run_overrides_and_irrelevance_feedback_are_persisted(self) -> None:
        created = self.client.post(
            "/v1/tickets/CH-001/runs",
            json={
                "pipeline_version": "PIPE-MMIV@4.0",
                "initiated_by": "Ana Souza",
                "execution_mode": "replay",
                "input_overrides": {
                    "purchase_order": "4500012346",
                    "consultant_note": "Número conferido no anexo do chamado.",
                },
            },
        ).json()
        completed = self.client.get(f"/v1/runs/{created['id']}").json()
        self.assertEqual(completed["result_json"]["extraction"]["po"], "4500012346")
        trace = self.client.get(f"/v1/runs/{created['id']}/trace").json()
        self.assertIn(
            "run.input_overrides_applied",
            {event["event_type"] for event in trace["audit_events"]},
        )
        source_id = trace["retrieval"][0]["results_json"][0]["id"]

        feedback = self.client.post(
            f"/v1/runs/{created['id']}/feedback",
            json={
                "kind": "retrieval_irrelevant",
                "target_id": source_id,
                "actor": "Ana Souza",
                "reason": "Documento não explica a correção informada pelo consultor.",
            },
        )

        self.assertEqual(feedback.status_code, 201)
        updated_trace = self.client.get(f"/v1/runs/{created['id']}/trace").json()
        self.assertEqual(updated_trace["human_actions"][-1]["action"], "feedback_retrieval_irrelevant")

        reanalysis = self.client.post(
            "/v1/tickets/CH-001/runs",
            json={
                "pipeline_version": "PIPE-MMIV@4.0",
                "initiated_by": "Ana Souza",
                "execution_mode": "replay",
                "excluded_tool_names": ["get_supplier_invoice"],
            },
        ).json()
        reanalyzed = self.client.get(f"/v1/runs/{reanalysis['id']}").json()
        self.assertNotIn(source_id, reanalyzed["result_json"]["evidence"]["source_ids"])
        reanalysis_trace = self.client.get(f"/v1/runs/{reanalysis['id']}/trace").json()
        self.assertNotIn(
            "get_supplier_invoice",
            {call["tool_name"] for call in reanalysis_trace["tool_calls"]},
        )

        invalid = self.client.post(
            f"/v1/runs/{created['id']}/feedback",
            json={
                "kind": "tool_irrelevant",
                "target_id": "UNKNOWN",
                "actor": "Ana Souza",
                "reason": "Alvo inexistente.",
            },
        )
        self.assertEqual(invalid.status_code, 422)

    def test_rejects_run_for_unknown_ticket(self) -> None:
        response = self.client.post(
            "/v1/tickets/UNKNOWN/runs",
            json={"pipeline_version": "PIPE-MMIV@4.0", "initiated_by": "Ana Souza"},
        )
        self.assertEqual(response.status_code, 404)

    def test_rejects_unknown_or_unpublished_pipeline(self) -> None:
        unknown = self.client.post(
            "/v1/tickets/CH-001/runs",
            json={"pipeline_version": "UNKNOWN@1", "initiated_by": "Ana Souza"},
        )
        draft = self.client.post(
            "/v1/tickets/CH-001/runs",
            json={"pipeline_version": "DEALER-SAP@1.0", "initiated_by": "Ana Souza"},
        )
        self.assertEqual(unknown.status_code, 422)
        self.assertEqual(draft.status_code, 422)

    def test_live_is_default_and_fails_safe_without_key(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            response = self.client.post(
                "/v1/tickets/CH-001/runs",
                json={
                    "pipeline_version": "PIPE-MMIV@4.0",
                    "initiated_by": "Ana Souza",
                },
            )
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["execution_mode"], "live")
        completed = self.client.get(f"/v1/runs/{response.json()['id']}").json()
        self.assertEqual(completed["status"], "failed")
        self.assertEqual(completed["decision_json"]["rule"], "R4")

    def test_openrouter_live_configuration_is_explicit_and_fails_safe_without_key(self) -> None:
        with patch.dict("os.environ", {"LLM_PROVIDER": "openrouter"}, clear=True):
            response = self.client.post(
                "/v1/tickets/CH-001/runs",
                json={
                    "pipeline_version": "PIPE-MMIV@4.0",
                    "initiated_by": "Ana Souza",
                    "execution_mode": "live",
                },
            )
        self.assertEqual(response.status_code, 202)
        completed = self.client.get(f"/v1/runs/{response.json()['id']}").json()
        self.assertEqual(completed["status"], "failed")
        self.assertEqual(completed["config_snapshot"]["llm_provider"], "openrouter")
        self.assertEqual(completed["config_snapshot"]["llm_model"], "openai/gpt-5.6-luna")
        self.assertEqual(completed["decision_json"]["rule"], "R4")

    def test_human_action_requires_completed_run_and_persists_actor(self) -> None:
        repository = self.client.app.state.repository
        queued = repository.create_run("CH-001", "PIPE-MMIV@4.0", "Ana Souza")
        blocked = self.client.post(
            f"/v1/runs/{queued['id']}/human-actions",
            json={"action": "approve", "actor": "Ana Souza"},
        )
        self.assertEqual(blocked.status_code, 409)

        repository.start_run(queued["id"])
        repository.finish_run(
            queued["id"],
            status="completed",
            result={"draft": {"resposta_ao_solicitante": "Resposta revisada."}},
            decision={"rule": "R6", "outcome": "consultant_draft"},
            cost_usd=Decimal("0"),
        )
        approved = self.client.post(
            f"/v1/runs/{queued['id']}/human-actions",
            json={"action": "approve", "actor": "Ana Souza"},
        )
        self.assertEqual(approved.status_code, 201)
        trace = self.client.get(f"/v1/runs/{queued['id']}/trace").json()
        self.assertEqual(trace["human_actions"][0]["actor"], "Ana Souza")
        self.assertEqual(trace["audit_events"][-1]["event_type"], "human.approve")

    def test_edit_then_approve_publishes_effective_text_and_resolves_ticket(self) -> None:
        created = self.client.post(
            "/v1/tickets/CH-001/runs",
            json={
                "pipeline_version": "PIPE-MMIV@4.0",
                "initiated_by": "Ana Souza",
                "execution_mode": "replay",
            },
        ).json()
        edited_text = (
            "A fatura 5105600123 do pedido 4500012345 tem desvio de 12%. "
            "Compras e Contas a Pagar farão a conferência; não haverá liberação automática."
        )
        edited = self.client.post(
            f"/v1/runs/{created['id']}/human-actions",
            json={"action": "edit", "actor": "Ana Souza", "response_text": edited_text},
        )
        self.assertEqual(edited.status_code, 201)
        self.assertEqual(edited.json()["work_state"], "draft_ready")
        reopened = self.client.get("/v1/tickets/CH-001").json()
        self.assertEqual(reopened["work_state"], "draft_ready")
        self.assertEqual(reopened["runs"][0]["effective_response"], edited_text)

        approved = self.client.post(
            f"/v1/runs/{created['id']}/human-actions",
            json={"action": "approve", "actor": "Ana Souza"},
        )
        self.assertEqual(approved.status_code, 201)
        self.assertEqual(approved.json()["work_state"], "resolved_consultant")
        self.assertEqual(approved.json()["response_text"], edited_text)
        trace = self.client.get(f"/v1/runs/{created['id']}/trace").json()
        publication = trace["human_actions"][-1]
        self.assertEqual(publication["action"], "approve")
        self.assertEqual(publication["actor"], "Ana Souza")
        self.assertEqual(publication["payload_json"]["published_text"], edited_text)
        self.assertEqual(publication["payload_json"]["itsm_action"], "add_public_reply")
        channel = self.client.get("/v1/tickets/CH-001").json()["channel_record"]
        public = [
            item
            for item in channel["messages"]
            if item.get("message_id") == f"{created['id']}-PUBLIC"
        ]
        self.assertEqual(len(public), 1)
        self.assertEqual(public[0]["body"], edited_text)
        self.assertEqual(public[0]["visibility"], "public")

    def test_reject_escalate_and_information_request_change_visible_state(self) -> None:
        repository = self.client.app.state.repository
        for action, payload, expected_state in (
            ("reject", {"reason": "Hipótese incompatível com o anexo."}, "rejected"),
            ("escalate", {"target_queue": "SAP-MM-IV-N2"}, "escalated"),
            (
                "send_information_request",
                {"response_text": "Informe o número da fatura e anexe a mensagem exibida."},
                "waiting_requester",
            ),
        ):
            with self.subTest(action=action):
                run = repository.create_run("CH-008", "PIPE-MMIV@4.0", "Ana Souza")
                repository.finish_run(
                    run["id"],
                    status="completed",
                    result={"output": {"message": "Informe os dados."}},
                    decision={"rule": "R3", "outcome": "waiting_requester"},
                )
                response = self.client.post(
                    f"/v1/runs/{run['id']}/human-actions",
                    json={"action": action, "actor": "Ana Souza", **payload},
                )
                self.assertEqual(response.status_code, 201)
                self.assertEqual(response.json()["work_state"], expected_state)

    def test_reject_edit_and_escalate_require_context(self) -> None:
        repository = self.client.app.state.repository
        run = repository.create_run("CH-001", "PIPE-MMIV@4.0", "Ana Souza")
        repository.finish_run(
            run["id"],
            status="completed",
            result={},
            decision={"rule": "R6"},
        )
        for action in ("reject", "edit", "escalate"):
            response = self.client.post(
                f"/v1/runs/{run['id']}/human-actions",
                json={"action": action, "actor": "Ana Souza"},
            )
            self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
