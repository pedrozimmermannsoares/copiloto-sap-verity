import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from copilot.llm import (
    LLMConfigurationError,
    LLMRateLimitError,
    LLMRequestError,
    LLMResponseError,
    OpenAIResponsesAdapter,
    OPENROUTER_BASE_URL,
    OpenRouterResponsesAdapter,
    ReplayAdapter,
    ReplayCaseNotFound,
    create_llm_adapter,
)


class FakeResponses:
    def __init__(self, responses=None, error=None):
        self.responses = list(responses or [])
        self.error = error
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.error is not None:
            raise self.error
        return self.responses.pop(0)


class FakeClient:
    def __init__(self, responses=None, error=None):
        self.responses = FakeResponses(responses, error=error)


class FakeChatClient:
    def __init__(self, responses=None, error=None):
        self.chat = SimpleNamespace(completions=FakeResponses(responses, error=error))


def response(payload, response_id="resp_test"):
    return SimpleNamespace(
        id=response_id,
        output_text=json.dumps(payload, ensure_ascii=False),
        usage=SimpleNamespace(
            input_tokens=123,
            input_tokens_details=SimpleNamespace(cached_tokens=23),
            output_tokens=45,
            output_tokens_details=SimpleNamespace(reasoning_tokens=7),
        ),
    )


def chat_response(payload, response_id="gen_test"):
    return SimpleNamespace(
        id=response_id,
        choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(payload, ensure_ascii=False)))],
        usage=SimpleNamespace(
            prompt_tokens=321,
            prompt_tokens_details=SimpleNamespace(cached_tokens=21),
            completion_tokens=54,
            completion_tokens_details=SimpleNamespace(reasoning_tokens=9),
        ),
    )


class ReplayAdapterTests(unittest.TestCase):
    def test_loads_all_ten_versioned_cases_and_is_deterministic(self):
        adapter = ReplayAdapter()

        self.assertEqual(len(adapter.case_ids), 10)
        self.assertEqual(adapter.case_ids[0], "CH-001")
        first = adapter.extract({"id": "CH-006", "text": "ignored by replay"})
        second = adapter.extract({"id": "CH-006", "text": "different input"})
        draft = adapter.generate({"ticket_id": "CH-006", "extraction": first})

        self.assertEqual(first, second)
        self.assertEqual(draft["schema_version"], "draft@1.0.0")
        self.assertEqual(adapter.telemetry[-1]["response_id"], "replay:CH-006:generate")

    def test_factory_replay_does_not_require_or_use_openai_key(self):
        with patch.dict(
            os.environ,
            {
                "LLM_PROVIDER": "replay",
                "OPENAI_API_KEY": "should-not-matter",
                "OPENROUTER_API_KEY": "also-ignored",
            },
            clear=True,
        ):
            adapter = create_llm_adapter()

        self.assertIsInstance(adapter, ReplayAdapter)
        self.assertEqual(adapter.provider, "replay")

    def test_strict_replay_refuses_unrecorded_human_context(self):
        adapter = ReplayAdapter()
        with self.assertRaisesRegex(ReplayCaseNotFound, "replay_input_not_recorded"):
            adapter.generate(
                {
                    "ticket_id": "CH-001",
                    "ticket": {"messages": [], "attachments": []},
                    "human_context": {"consultant_note": "Premissa não gravada."},
                }
            )


class OpenAIResponsesAdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.replay = ReplayAdapter()
        cls.extraction = cls.replay.extract({"id": "CH-001"})
        cls.draft = cls.replay.generate({"ticket_id": "CH-001"})

    def make_adapter(self, fake):
        return OpenAIResponsesAdapter(client=fake, max_schema_retries=1)

    def test_live_adapter_loads_latest_maintained_prompt_version(self):
        project_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree(project_root / "prompts", root / "prompts")
            shutil.copytree(project_root / "schemas", root / "schemas")
            latest = root / "data" / "prompts" / "diagnose-plan.v1.0.1.md"
            latest.parent.mkdir(parents=True)
            latest.write_text(
                (root / "prompts" / "diagnose-plan.v1.0.0.md").read_text(encoding="utf-8")
                + "\n- Linha mantida pela interface.\n",
                encoding="utf-8",
            )

            adapter = OpenAIResponsesAdapter(client=FakeClient(), root=root)

        self.assertEqual(adapter.draft_prompt_version, "diagnose-plan@1.0.1")
        self.assertEqual(adapter.draft_prompt_path.name, "diagnose-plan.v1.0.1.md")
        self.assertIn("Linha mantida pela interface", adapter._draft_prompt)

    def test_extract_sends_strict_responses_payload_and_parses_usage(self):
        fake = FakeClient([response(self.extraction)])
        adapter = self.make_adapter(fake)

        result = adapter.extract({"id": "CH-001", "text": "relato sintético"})
        payload = fake.responses.calls[0]

        self.assertEqual(result, self.extraction)
        self.assertEqual(payload["model"], "gpt-5.6-luna")
        self.assertFalse(payload["store"])
        self.assertEqual(payload["reasoning"], {"effort": "low"})
        self.assertEqual(payload["max_output_tokens"], 800)
        self.assertEqual(payload["text"]["format"]["type"], "json_schema")
        self.assertTrue(payload["text"]["format"]["strict"])
        self.assertEqual(payload["text"]["format"]["name"], "extract_identify_v1")
        self.assertEqual(adapter.telemetry[-1]["response_id"], "resp_test")
        self.assertEqual(adapter.telemetry[-1]["input_tokens"], 123)
        self.assertEqual(adapter.telemetry[-1]["cached_input_tokens"], 23)
        self.assertEqual(adapter.telemetry[-1]["output_tokens"], 45)
        self.assertEqual(adapter.telemetry[-1]["reasoning_tokens"], 7)
        self.assertGreaterEqual(adapter.telemetry[-1]["latency_ms"], 0)
        self.assertNotIn("relato sintético", json.dumps(adapter.telemetry))

    def test_generate_uses_second_versioned_prompt_and_fallback_output_parsing(self):
        output = SimpleNamespace(
            id="resp_generate",
            output=None,
            usage={"input_tokens": 10, "output_tokens": 20, "reasoning_tokens": 2},
        )
        output.output = [SimpleNamespace(content=[SimpleNamespace(type="output_text", text=json.dumps(self.draft))])]
        fake = FakeClient([output])
        adapter = self.make_adapter(fake)

        result = adapter.generate({"ticket_id": "CH-001", "extraction": self.extraction})
        payload = fake.responses.calls[0]

        self.assertEqual(result, self.draft)
        self.assertIn(adapter.draft_prompt_version, payload["instructions"])
        self.assertEqual(payload["max_output_tokens"], 1600)
        self.assertEqual(payload["text"]["format"]["name"], "diagnose_plan_v1")
        self.assertEqual(adapter.telemetry[-1]["reasoning_tokens"], 2)

    def test_invalid_schema_gets_one_retry_and_attempts_are_logged(self):
        fake = FakeClient([response({"wrong": True}, "resp_bad"), response(self.extraction, "resp_good")])
        adapter = self.make_adapter(fake)

        result = adapter.extract({"id": "CH-001"})

        self.assertEqual(result, self.extraction)
        self.assertEqual(len(fake.responses.calls), 2)
        self.assertEqual([item["status"] for item in adapter.last_call_telemetry], ["schema_error", "ok"])
        self.assertEqual([item["attempt"] for item in adapter.last_call_telemetry], [1, 2])

    def test_schema_retry_is_capped_at_one_even_if_configured_higher(self):
        fake = FakeClient([response({"wrong": True}, "resp_bad1"), response({"wrong": True}, "resp_bad2")])
        adapter = OpenAIResponsesAdapter(client=fake, max_schema_retries=99)

        with self.assertRaises(LLMResponseError):
            adapter.extract({"id": "CH-001"})

        self.assertEqual(len(fake.responses.calls), 2)
        self.assertEqual([item["attempt"] for item in adapter.last_call_telemetry], [1, 2])

    def test_draft_citations_must_reference_declared_sources(self):
        invalid = json.loads(json.dumps(self.draft))
        invalid["fatos"][0]["fonte_ids"] = ["UNKNOWN-SOURCE"]
        fake = FakeClient([response(invalid, "resp_bad"), response(self.draft, "resp_good")])
        adapter = self.make_adapter(fake)

        result = adapter.generate({"ticket_id": "CH-001"})

        self.assertEqual(result, self.draft)
        self.assertEqual([item["status"] for item in adapter.last_call_telemetry], ["schema_error", "ok"])

    def test_provider_error_is_sanitized_and_never_logs_secret(self):
        secret = "super-secret-api-key"
        fake = FakeClient(error=RuntimeError(f"OPENAI_API_KEY={secret}"))
        adapter = self.make_adapter(fake)

        with self.assertRaises(LLMRequestError) as error:
            adapter.extract({"id": "CH-001"})

        self.assertNotIn(secret, str(error.exception))
        self.assertNotIn(secret, json.dumps(adapter.telemetry))
        self.assertEqual(adapter.telemetry[0]["error_type"], "RuntimeError")

    def test_factory_requires_key_only_for_selected_live_provider(self):
        with patch.dict(os.environ, {"LLM_PROVIDER": "openai"}, clear=True):
            with self.assertRaisesRegex(LLMConfigurationError, "OPENAI_API_KEY"):
                create_llm_adapter()

        fake = FakeClient([response(self.extraction)])
        with patch.dict(os.environ, {"LLM_PROVIDER": "openai"}, clear=True):
            adapter = create_llm_adapter(client=fake)
        self.assertIsInstance(adapter, OpenAIResponsesAdapter)

    def test_openrouter_responses_transport_uses_exact_luna_slug_and_strict_controls(self):
        fake = FakeClient([response(self.extraction)])
        with patch.dict(os.environ, {"OPENROUTER_TRANSPORT": "responses"}):
            adapter = create_llm_adapter(provider="openrouter", client=fake)

        adapter.extract({"id": "CH-001"})
        payload = fake.responses.calls[0]

        self.assertIsInstance(adapter, OpenRouterResponsesAdapter)
        self.assertEqual(adapter.provider, "openrouter")
        self.assertEqual(payload["model"], "openai/gpt-5.6-luna")
        self.assertFalse(payload["store"])
        self.assertEqual(
            payload["extra_body"]["provider"],
            {
                "allow_fallbacks": True,
                "require_parameters": True,
                "data_collection": "deny",
                "zdr": True,
            },
        )
        self.assertEqual(payload["text"]["format"]["type"], "json_schema")

    def test_openrouter_factory_defaults_to_chat_completions(self):
        fake = FakeChatClient([chat_response(self.extraction)])
        with patch.dict(os.environ, {}, clear=True):
            adapter = create_llm_adapter(provider="openrouter", client=fake)

        result = adapter.extract({"id": "CH-001"})

        self.assertEqual(result, self.extraction)
        self.assertEqual(adapter.transport, "chat_completions")
        self.assertEqual(fake.chat.completions.calls[0]["response_format"]["type"], "json_schema")

    def test_openrouter_requires_its_own_key_only_when_selected(self):
        with patch.dict(os.environ, {"LLM_PROVIDER": "openrouter"}, clear=True):
            with self.assertRaisesRegex(LLMConfigurationError, "OPENROUTER_API_KEY"):
                create_llm_adapter()

        fake = FakeClient([response(self.extraction)])
        with patch.dict(os.environ, {"LLM_PROVIDER": "openrouter"}, clear=True):
            adapter = create_llm_adapter(client=fake)
        self.assertIsInstance(adapter, OpenRouterResponsesAdapter)

    def test_openrouter_client_uses_the_official_api_base_url(self):
        with patch("openai.OpenAI", return_value=FakeClient()) as constructor:
            OpenRouterResponsesAdapter(api_key="test-token")
        constructor.assert_called_once_with(
            api_key="test-token",
            base_url=OPENROUTER_BASE_URL,
            timeout=45.0,
            max_retries=0,
        )

    def test_openrouter_can_pin_a_non_zdr_provider_for_synthetic_smoke_only(self):
        fake = FakeClient([response(self.extraction)])
        adapter = OpenRouterResponsesAdapter(
            client=fake,
            zdr=False,
            require_parameters=False,
            allow_fallbacks=False,
            provider_only="amazon-bedrock/us-east-1",
        )
        adapter.extract({"id": "CH-001"})
        controls = fake.responses.calls[0]["extra_body"]["provider"]
        self.assertNotIn("zdr", controls)
        self.assertFalse(controls["require_parameters"])
        self.assertEqual(controls["only"], ["amazon-bedrock/us-east-1"])
        self.assertEqual(controls["data_collection"], "deny")
        self.assertFalse(controls["allow_fallbacks"])

    def test_openrouter_surfaces_rate_limit_envelope_and_retries_once(self):
        rate_limited = SimpleNamespace(
            id="gen_rate_limited",
            choices=None,
            usage=None,
            error={"code": 429, "message": "provider detail must remain private"},
        )
        fake = FakeChatClient([rate_limited, rate_limited])
        adapter = OpenRouterResponsesAdapter(client=fake, transport="chat_completions")

        with self.assertRaises(LLMRateLimitError):
            adapter.extract({"id": "CH-001"})

        self.assertEqual(len(fake.chat.completions.calls), 2)
        self.assertEqual(
            [item["status"] for item in adapter.last_call_telemetry],
            ["request_error", "request_error"],
        )
        self.assertEqual(
            [item["error_type"] for item in adapter.last_call_telemetry],
            ["LLMRateLimitError", "LLMRateLimitError"],
        )
        self.assertNotIn("provider detail", json.dumps(adapter.telemetry))

    def test_openrouter_chat_transport_preserves_schema_and_excludes_reasoning(self):
        fake = FakeChatClient([chat_response(self.extraction)])
        adapter = OpenRouterResponsesAdapter(
            client=fake,
            zdr=False,
            require_parameters=False,
            provider_only="amazon-bedrock/us-east-1",
            transport="chat_completions",
        )

        result = adapter.extract({"id": "CH-001"})
        payload = fake.chat.completions.calls[0]

        self.assertEqual(result, self.extraction)
        self.assertEqual(payload["model"], "openai/gpt-5.6-luna")
        self.assertEqual(payload["response_format"]["type"], "json_schema")
        self.assertTrue(payload["response_format"]["json_schema"]["strict"])
        self.assertEqual(payload["extra_body"]["reasoning"], {"effort": "low", "exclude": True})
        self.assertEqual(adapter.telemetry[-1]["response_id"], "gen_test")
        self.assertEqual(adapter.telemetry[-1]["input_tokens"], 321)
        self.assertEqual(adapter.telemetry[-1]["cached_input_tokens"], 21)
        self.assertEqual(adapter.telemetry[-1]["output_tokens"], 54)
        self.assertEqual(adapter.telemetry[-1]["reasoning_tokens"], 9)

        fake_generate = FakeChatClient([chat_response(self.draft, "gen_draft")])
        generate_adapter = OpenRouterResponsesAdapter(
            client=fake_generate,
            zdr=False,
            require_parameters=False,
            provider_only="azure/eu",
            transport="chat_completions",
        )
        generate_adapter.generate({"ticket_id": "CH-001"})
        self.assertEqual(fake_generate.chat.completions.calls[0]["max_completion_tokens"], 3200)


if __name__ == "__main__":
    unittest.main()
