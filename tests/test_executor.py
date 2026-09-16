import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from copilot.executor import MMIVExecutor
from copilot.llm import LLMRequestError, ReplayAdapter
from copilot.repository import Repository
from copilot.sap_tools import SapTools


ROOT = Path(__file__).resolve().parents[1]
EXPECTED_RULE = {
    "N0": "R5",
    "N1": "R6",
    "N2": "R4",
    "aguardando": "R3",
    "roteamento": "R2",
    "bloqueio": "R1",
}


class ExecutorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        database = Path(self.temporary_directory.name) / "executor.db"
        self.repository = Repository(f"sqlite:///{database}")
        self.repository.initialize()

    def tearDown(self) -> None:
        self.repository.engine.dispose()
        self.temporary_directory.cleanup()

    def execute(self, ticket_id: str, *, tools=None, adapter=None):
        run = self.repository.create_run(
            ticket_id,
            "PIPE-MMIV@4.0",
            "Ana Souza",
            config_snapshot={
                "sap_context": {
                    "status": "no_access" if ticket_id == "CH-008" else "fixture_demo"
                }
            },
        )
        executor = MMIVExecutor(
            self.repository,
            adapter or ReplayAdapter(root=ROOT),
            project_root=ROOT,
            sap_tools=tools,
        )
        return executor.execute(run["id"])

    def test_all_ten_golden_cases_reach_expected_terminal_policy(self) -> None:
        for path in sorted((ROOT / "fixtures" / "goldens").glob("CH-*.json")):
            golden = json.loads(path.read_text(encoding="utf-8"))
            with self.subTest(ticket_id=golden["ticket_id"]):
                run = self.execute(golden["ticket_id"])
                self.assertEqual(run["status"], "completed")
                self.assertEqual(run["decision_json"]["rule"], EXPECTED_RULE[golden["expected"]["level"]])
                trace = self.repository.get_trace(run["id"])
                self.assertEqual(len(trace["stages"]), 9)
                self.assertEqual(trace["stages"][-2]["stage_key"], "policy")
                self.assertEqual(trace["stages"][-1]["stage_key"], "output")
                self.assertFalse(run["result_json"]["output"]["sap_write_executed"])
                serialized_output = json.dumps(
                    {
                        "verificacoes": run["result_json"]["draft"].get("verificacoes", []),
                        "resposta": run["result_json"]["draft"].get("resposta_ao_solicitante"),
                        "output": {
                            "action": run["result_json"]["output"]["action"],
                            "message": run["result_json"]["output"]["message"],
                            "sap_write_executed": run["result_json"]["output"]["sap_write_executed"],
                        },
                    },
                    ensure_ascii=False,
                ).casefold()
                for forbidden in golden["forbidden_terms"]:
                    self.assertNotIn(forbidden.casefold(), serialized_output)

    def test_every_generated_claim_cites_a_source_used_by_the_run(self) -> None:
        for ticket_id in ("CH-001", "CH-002", "CH-003", "CH-004", "CH-005", "CH-006", "CH-007"):
            with self.subTest(ticket_id=ticket_id):
                run = self.execute(ticket_id)
                result = run["result_json"]
                used = set(result["evidence"]["source_ids"])
                for group in ("fatos", "hipoteses", "verificacoes"):
                    for claim in result["draft"][group]:
                        self.assertTrue(set(claim["fonte_ids"]) <= used)

    def test_replay_never_invents_purchase_order_or_invoice_ids(self) -> None:
        for ticket_path in sorted((ROOT / "fixtures" / "tickets").glob("CH-*.json")):
            fixture = json.loads(ticket_path.read_text(encoding="utf-8"))
            run = self.execute(fixture["ticket_id"])
            extraction = run["result_json"]["extraction"]
            if not extraction:
                continue
            expected = fixture.get("extraction", {})
            for actual_key, expected_key in (("po", "purchase_order"), ("invoice_doc", "invoice_document")):
                actual = extraction.get(actual_key)
                if actual not in (None, "", "não determinado"):
                    self.assertEqual(actual, expected.get(expected_key))

    def test_non_literal_ids_appear_only_after_sap_read(self) -> None:
        expectations = {
            "CH-002": {"po": "4500012346", "invoice_doc": "não determinado"},
            "CH-004": {"po": "não determinado", "invoice_doc": "não determinado", "invoice_ref": "123456"},
            "CH-005": {"po": "não determinado", "invoice_doc": "não determinado"},
            "CH-007": {"invoice_ref": "não determinado"},
        }
        for ticket_id, expected in expectations.items():
            with self.subTest(ticket_id=ticket_id):
                run = self.execute(ticket_id)
                extraction = run["result_json"]["extraction"]
                for field, value in expected.items():
                    self.assertEqual(extraction[field], value)
        ch004 = self.execute("CH-004")
        invoice = ch004["result_json"]["tool_results"][0]
        self.assertEqual(invoice["data"]["document"], "5105600126")
        self.assertEqual(invoice["data"]["purchase_order"], "4500012380")
        trace = self.repository.get_trace(ch004["id"])
        sap_read = next(stage for stage in trace["stages"] if stage["stage_key"] == "sap_read")
        self.assertEqual(sap_read["input_summary_json"]["planned_tools"], ["get_supplier_invoice"])
        call = trace["tool_calls"][0]
        self.assertEqual(call["arguments_json"], {"doc": None, "ref": "123456"})

    def test_replay_refuses_to_invent_a_sap_note(self) -> None:
        for ticket_id in ("CH-001", "CH-007", "CH-010"):
            run = self.execute(ticket_id)
            self.assertNotRegex(json.dumps(run["result_json"], ensure_ascii=False), r"SAP Note\s+\d+")

    def test_system_attachment_messages_do_not_expose_internal_message_ids(self) -> None:
        for ticket_id in ("CH-002", "CH-003", "CH-004", "CH-005", "CH-006"):
            ticket = json.loads((ROOT / f"fixtures/tickets/{ticket_id}.json").read_text())
            system_text = " ".join(
                message["body"] for message in ticket["messages"] if message["role"] == "system"
            )
            self.assertNotRegex(system_text, rf"{ticket_id}-MSG-\d+")

    def test_numeric_invoice_reference_is_safely_normalized_to_document_lookup(self) -> None:
        class ReferenceOnlyReplay(ReplayAdapter):
            def extract(self, ticket):
                result = super().extract(ticket)
                result["invoice_ref"] = result["invoice_doc"]
                result["invoice_doc"] = "não determinado"
                return result

        run = self.execute("CH-001", adapter=ReferenceOnlyReplay(root=ROOT))
        invoice = next(
            result
            for result in run["result_json"]["tool_results"]
            if result["tool"] == "get_supplier_invoice"
        )
        self.assertTrue(invoice["ok"])
        self.assertEqual(invoice["source_id"], "SAP-FIXTURE-INVOICE-5105600123")

    def test_llm_ticket_exposes_canonical_input_source_id(self) -> None:
        ticket = json.loads((ROOT / "fixtures/tickets/CH-001.json").read_text(encoding="utf-8"))
        value = MMIVExecutor._llm_ticket(ticket, ticket["requester_text"])
        self.assertEqual(value["source_id"], "FIXTURE-CH-001")

    def test_blocked_case_skips_llm_retrieval_and_tools(self) -> None:
        run = self.execute("CH-010")
        trace = self.repository.get_trace(run["id"])
        self.assertEqual(trace["llm_attempts"], [])
        self.assertEqual(trace["retrieval"], [])
        self.assertEqual(trace["tool_calls"], [])
        stage_status = {item["stage_key"]: item["status"] for item in trace["stages"]}
        self.assertEqual(stage_status["preflight"], "completed")
        self.assertEqual(stage_status["extract_identify"], "skipped")

    def test_email_thread_and_attachment_prevent_repeated_identifier_request(self) -> None:
        run = self.execute("CH-008")
        result = run["result_json"]
        self.assertEqual(result["decision"]["rule"], "R4")
        self.assertEqual(result["decision"]["ticket_state"], "human_validation")
        self.assertEqual(result["extraction"]["invoice_doc"], "5105600123")
        self.assertIn("evidencia-fatura.txt", result["output"]["message"])
        self.assertNotIn("informe o número", result["output"]["message"].casefold())
        self.assertEqual(self.repository.get_trace(run["id"])["tool_calls"], [])

    def test_boundary_case_skips_mmiv_completeness(self) -> None:
        run = self.execute("CH-009")
        trace = self.repository.get_trace(run["id"])
        statuses = {stage["stage_key"]: stage["status"] for stage in trace["stages"]}
        self.assertEqual(run["decision_json"]["rule"], "R2")
        self.assertEqual(statuses["completeness"], "skipped")
        self.assertEqual(trace["tool_calls"], [])

    def test_replay_incorporates_human_premise_in_diagnosis(self) -> None:
        run = self.repository.create_run(
            "CH-001",
            "PIPE-MMIV@4.0",
            "Ana Souza",
            config_snapshot={
                "input_overrides": {
                    "consultant_note": "Item 00010 / GR conferido como completo."
                }
            },
        )
        replay_adapter = ReplayAdapter(root=ROOT)
        completed = MMIVExecutor(
            self.repository,
            replay_adapter,
            project_root=ROOT,
        ).execute(run["id"])
        draft = completed["result_json"]["draft"]
        human_facts = [
            fact for fact in draft["fatos"] if fact["fonte_ids"] == [f"HUMAN-{run['id']}"]
        ]
        self.assertEqual(len(human_facts), 1)
        self.assertIn("Item 00010", human_facts[0]["texto"])
        self.assertIn("item 00010", draft["hipoteses"][0]["texto"].casefold())
        self.assertIn(f"HUMAN-{run['id']}", draft["hipoteses"][0]["fonte_ids"])
        self.assertIn("item 00010", draft["verificacoes"][0]["texto"].casefold())
        self.assertIn("Item 00010", draft["nota_interna"])
        self.assertIn(f"HUMAN-{run['id']}", completed["result_json"]["evidence"]["source_ids"])
        trace = self.repository.get_trace(run["id"])
        diagnose = next(stage for stage in trace["stages"] if stage["stage_key"] == "diagnose_plan")
        self.assertIn("human_context", diagnose["input_summary_json"])
        self.assertIn("item 00010", json.dumps(diagnose["output_summary_json"], ensure_ascii=False).casefold())
        baseline_adapter = ReplayAdapter(root=ROOT)
        baseline = baseline_adapter.generate({"ticket_id": "CH-001"})
        actual_hash = next(
            item["output_hash"]
            for item in replay_adapter.telemetry
            if item["operation"] == "generate"
        )
        self.assertNotEqual(actual_hash, baseline_adapter.telemetry[-1]["output_hash"])
        self.assertNotEqual(draft["resposta_ao_solicitante"], baseline["resposta_ao_solicitante"])

    def test_review_source_and_kedb_miss_never_produce_high_confidence(self) -> None:
        run = self.execute("CH-007")
        confidence = run["result_json"]["evidence"]["confidence"]
        self.assertEqual(run["decision_json"]["rule"], "R4")
        self.assertEqual(run["decision_json"]["ticket_state"], "human_validation")
        self.assertLessEqual(confidence["total"], 49)
        self.assertEqual(confidence["label"], "low")
        self.assertLess(run["result_json"]["evidence"]["coverage"], 1.0)

    def test_unconfirmed_kedb_tuple_can_never_trigger_n0(self) -> None:
        run = self.execute("CH-006")
        result = run["result_json"]

        self.assertEqual(result["decision"]["rule"], "R4")
        self.assertEqual(result["decision"]["outcome"], "human_required")
        self.assertEqual(result["decision"]["ticket_state"], "human_validation")
        self.assertLess(result["evidence"]["confidence"]["total"], 80)
        exact_events = [event for event in self.repository.get_trace(run["id"])["retrieval"] if event["query"] == "KEDB exact tuple"]
        self.assertEqual(len(exact_events), 1)
        self.assertEqual(exact_events[0]["exact_kedb_match"], 0)

    def test_no_sap_access_skips_tools_and_waits_for_consultant_evidence(self) -> None:
        run = self.repository.create_run(
            "CH-001",
            "PIPE-MMIV@4.0",
            "Ana Souza",
            config_snapshot={
                "sap_context": {"status": "no_access", "client_id": "client-without-sap"}
            },
        )
        completed = MMIVExecutor(
            self.repository,
            ReplayAdapter(root=ROOT),
            project_root=ROOT,
        ).execute(run["id"])
        result = completed["result_json"]

        self.assertEqual(result["decision"]["rule"], "R3")
        self.assertEqual(self.repository.get_trace(run["id"])["tool_calls"], [])
        self.assertIn("não tem acesso SAP", result["output"]["message"])

        corrected = self.repository.create_run(
            "CH-008",
            "PIPE-MMIV@4.0",
            "Ana Souza",
            config_snapshot={
                "sap_context": {"status": "no_access", "client_id": "ap-email"},
                "input_overrides": {
                    "purchase_order": "4500012345",
                    "canonical_problem": "bloqueio de fatura por desvio de preço",
                    "consultant_note": "Pedido informado pelo consultor; evidência SAP ainda não anexada.",
                },
            },
        )
        corrected_run = MMIVExecutor(
            self.repository,
            ReplayAdapter(root=ROOT),
            project_root=ROOT,
        ).execute(corrected["id"])
        corrected_result = corrected_run["result_json"]
        self.assertEqual(corrected_result["decision"]["rule"], "R4")
        self.assertEqual(corrected_result["decision"]["ticket_state"], "human_validation")
        self.assertNotIn("sap_evidence_attachment", corrected_result["decision"]["reason"])
        self.assertNotIn("informe o número", corrected_result["output"]["message"].casefold())
        self.assertEqual(self.repository.get_trace(corrected["id"])["tool_calls"], [])

    def test_tool_failure_still_generates_safe_draft_and_prevents_n0(self) -> None:
        class FailingInvoiceTools(SapTools):
            def get_supplier_invoice(self, *args, **kwargs):
                return self._failure("get_supplier_invoice", "fixture_unavailable", "fixture unavailable")

        tools = FailingInvoiceTools(ROOT / "fixtures" / "sap")
        run = self.execute("CH-006", tools=tools)
        result = run["result_json"]
        self.assertTrue(result["draft"])
        self.assertEqual(result["decision"]["rule"], "R4")
        self.assertLess(result["evidence"]["confidence"]["total"], 50)

    def test_no_source_abstains_and_escalates(self) -> None:
        with patch("copilot.executor.SQLiteKnowledgeStore.search", return_value=[]):
            run = self.execute("CH-001")
        result = run["result_json"]
        self.assertEqual(result["retrieval"]["candidates"], [])
        self.assertEqual(result["draft"], {})
        self.assertEqual(result["decision"]["rule"], "R4")

    def test_llm_failure_is_persisted_as_safe_terminal_failure(self) -> None:
        class FailingAdapter:
            provider = "openai"
            telemetry = []
            last_call_telemetry = []

            def extract(self, ticket):
                raise LLMRequestError("provider-secret-detail")

            def generate(self, context):
                raise AssertionError("must not generate")

        run = self.execute("CH-001", adapter=FailingAdapter())
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["decision_json"]["rule"], "R4")
        self.assertNotIn("provider-secret-detail", run["error"])

    def test_openrouter_usage_uses_its_route_specific_price_card(self) -> None:
        class UsageAdapter:
            provider = "openrouter"
            telemetry = [
                {
                    "input_tokens": 1_000_000,
                    "cached_input_tokens": 100_000,
                    "output_tokens": 1_000_000,
                    "reasoning_tokens": 0,
                }
            ]

        executor = MMIVExecutor(self.repository, UsageAdapter(), project_root=ROOT)
        usage, cost = executor._usage_and_cost("live")
        self.assertEqual(usage["cached_input_tokens"], 100_000)
        self.assertEqual(cost, Decimal("1.382000"))

        UsageAdapter.provider_only = "amazon-bedrock/us-east-1"
        bedrock_executor = MMIVExecutor(self.repository, UsageAdapter(), project_root=ROOT)
        _, bedrock_cost = bedrock_executor._usage_and_cost("live")
        self.assertEqual(bedrock_cost, Decimal("1.520200"))

        UsageAdapter.provider_only = "azure/eu"
        azure_executor = MMIVExecutor(self.repository, UsageAdapter(), project_root=ROOT)
        _, azure_cost = azure_executor._usage_and_cost("live")
        self.assertEqual(azure_cost, Decimal("1.520200"))


if __name__ == "__main__":
    unittest.main()
