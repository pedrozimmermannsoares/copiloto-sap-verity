import unittest
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import text

from copilot.repository import Repository
from copilot.trace import PriceCard, TokenUsage, estimate_llm_cost


class TraceCostTests(unittest.TestCase):
    def test_estimates_cost_with_cached_input(self) -> None:
        usage = TokenUsage(input_tokens=6_342, cached_input_tokens=0, output_tokens=911)
        price = PriceCard(
            version="openai-2026-09-14",
            input_per_million=Decimal("2.00"),
            cached_input_per_million=Decimal("0.20"),
            output_per_million=Decimal("12.00"),
        )

        estimate = estimate_llm_cost(usage, price)

        self.assertEqual(estimate.amount, Decimal("0.023616"))
        self.assertEqual(estimate.currency, "USD")
        self.assertEqual(estimate.price_card_version, "openai-2026-09-14")

    def test_rejects_cached_tokens_greater_than_input(self) -> None:
        with self.assertRaisesRegex(ValueError, "cached input"):
            TokenUsage(input_tokens=10, cached_input_tokens=11, output_tokens=1)


class TraceRepositoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = TemporaryDirectory()
        path = Path(self.temporary_directory.name) / "trace.db"
        self.repository = Repository(f"sqlite:///{path}")
        self.repository.initialize()

    def tearDown(self) -> None:
        self.repository.engine.dispose()
        self.temporary_directory.cleanup()

    def test_persists_stages_retries_tools_retrieval_and_final_decision(self) -> None:
        run = self.repository.create_run("CH-001", "PIPE-MMIV@4.0", "Ana", "replay")
        self.repository.start_run(run["id"])
        stage_id = self.repository.start_stage(run["id"], "extract_identify", 1, "input-hash")
        self.repository.record_llm_attempt(
            run["id"],
            {
                "stage_key": "extract_identify",
                "attempt": 1,
                "execution_mode": "replay",
                "model": "recorded:mmiv-v1",
                "prompt_version": "extract-identify@1",
                "prompt_hash": "prompt-hash",
                "status": "schema_error",
                "error": "authorization: Bearer should-not-be-stored",
            },
        )
        self.repository.record_llm_attempt(
            run["id"],
            {
                "stage_key": "extract_identify",
                "attempt": 2,
                "execution_mode": "replay",
                "model": "recorded:mmiv-v1",
                "prompt_version": "extract-identify@1",
                "prompt_hash": "prompt-hash",
                "response_hash": "response-hash",
                "status": "completed",
            },
        )
        self.repository.finish_stage(stage_id, status="completed", output_hash="response-hash", latency_ms=4)
        self.repository.record_retrieval(
            run["id"],
            query="desvio de preço",
            filters={"process": "MM-IV"},
            results=[{"id": "KB-IV-003", "score": 1.0}],
            exact_kedb_match=False,
        )
        self.repository.record_tool_call(
            run["id"],
            stage_key="sap_read",
            tool_name="get_purchase_order",
            arguments={"po": "4500012345"},
            result={"source_id": "tool:po:4500012345"},
            status="completed",
        )
        stored = self.repository.finish_run(
            run["id"],
            status="completed",
            result={"draft": "ok"},
            decision={"rule": "R6"},
            usage={"input_tokens": 10, "output_tokens": 5},
            cost_usd=Decimal("0"),
            latency_ms=12,
        )

        trace = self.repository.get_trace(run["id"])
        self.assertEqual(stored["status"], "completed")
        self.assertEqual(len(trace["stages"]), 1)
        self.assertEqual(len(trace["llm_attempts"]), 2)
        self.assertEqual(len(trace["retrieval"]), 1)
        self.assertEqual(len(trace["tool_calls"]), 1)
        self.assertNotIn("should-not-be-stored", trace["llm_attempts"][0]["error"])

        self.repository.record_human_action(run["id"], "CH-001", "approve", "Ana", {"response_text": "ok"})
        trace = self.repository.get_trace(run["id"])
        self.assertEqual(trace["human_actions"][0]["action"], "approve")
        self.assertEqual(trace["audit_events"][-1]["event_type"], "human.approve")

    def test_audit_payload_redacts_secrets_and_chain_of_thought(self) -> None:
        run = self.repository.create_run("CH-001", "PIPE-MMIV@4.0", "Ana")
        self.repository.record_audit_event(
            run["id"],
            "CH-001",
            "llm.completed",
            {"api_key": "secret-value", "chain_of_thought": "private", "facts": ["safe"]},
        )
        event = self.repository.list_audit_events("CH-001")[-1]
        self.assertEqual(event["payload_json"]["api_key"], "[REDACTED]")
        self.assertEqual(event["payload_json"]["chain_of_thought"], "[REDACTED]")
        self.assertEqual(event["payload_json"]["facts"], ["safe"])

    def test_initialize_migrates_foundation_database_without_deleting_runs(self) -> None:
        legacy_path = Path(self.temporary_directory.name) / "legacy.db"
        legacy = Repository(f"sqlite:///{legacy_path}")
        with legacy.engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TABLE runs (id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL, trigger TEXT NOT NULL, "
                    "initiated_by TEXT NOT NULL, pipeline_version TEXT NOT NULL, execution_mode TEXT NOT NULL, "
                    "status TEXT NOT NULL, cost_usd NUMERIC NOT NULL, created_at DATETIME NOT NULL, "
                    "config_snapshot JSON NOT NULL)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO runs VALUES ('RUN-OLD', 'CH-001', 'manual', 'Ana', 'PIPE-MMIV@3.3', "
                    "'replay', 'queued', 0, '2026-09-14', '{}')"
                )
            )
        legacy.initialize()
        old = legacy.get_run("RUN-OLD")
        self.assertEqual(old["trace_id"], "TRACE-LEGACY-RUN-OLD")
        self.assertEqual(old["input_tokens"], 0)
        legacy.engine.dispose()

    def test_initialize_recovers_interrupted_run_and_stage(self) -> None:
        database_path = Path(self.temporary_directory.name) / "recover.db"
        first = Repository(f"sqlite:///{database_path}")
        first.initialize()
        run = first.create_run("CH-001", "PIPE-MMIV@4.0", "Ana")
        first.start_run(run["id"])
        first.start_stage(run["id"], "diagnose_plan", 1, "input")
        first.engine.dispose()

        recovered = Repository(f"sqlite:///{database_path}")
        recovered.initialize()
        stored = recovered.get_run(run["id"])
        trace = recovered.get_trace(run["id"])
        self.assertEqual(stored["status"], "failed")
        self.assertEqual(stored["decision_json"]["rule"], "R4")
        self.assertEqual(trace["stages"][0]["status"], "failed")
        self.assertEqual(trace["audit_events"][-1]["event_type"], "run.recovered_after_restart")
        recovered.engine.dispose()


if __name__ == "__main__":
    unittest.main()
