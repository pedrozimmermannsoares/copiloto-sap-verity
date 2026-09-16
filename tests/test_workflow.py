import json
import unittest
from pathlib import Path

from copilot.configuration import ConfigurationStore
from copilot.workflow import WorkflowDefinition, WorkflowValidationError


class WorkflowDefinitionTests(unittest.TestCase):
    def make_linear_workflow(self, count: int) -> dict:
        stages = []
        for index in range(count):
            transitions = [] if index == count - 1 else [{"to": f"stage-{index + 1}"}]
            stages.append({"key": f"stage-{index}", "kind": "CODE", "transitions": transitions})
        return {"workflow_version": f"test@{count}", "entry_stage": "stage-0", "stages": stages}

    def test_accepts_two_stages_without_special_case(self) -> None:
        workflow = WorkflowDefinition.from_dict(self.make_linear_workflow(2))
        self.assertEqual(workflow.stage_count, 2)

    def test_accepts_ten_stages_without_special_case(self) -> None:
        workflow = WorkflowDefinition.from_dict(self.make_linear_workflow(10))
        self.assertEqual(workflow.stage_count, 10)

    def test_accepts_conditional_branches(self) -> None:
        payload = {
            "workflow_version": "branched@1",
            "entry_stage": "triage",
            "stages": [
                {
                    "key": "triage",
                    "kind": "LLM",
                    "transitions": [
                        {"when": "risk == 'normal'", "to": "diagnose"},
                        {"when": "risk == 'fiscal'", "to": "fiscal-specialist"},
                    ],
                },
                {"key": "diagnose", "kind": "LLM", "transitions": [{"to": "validate"}]},
                {
                    "key": "fiscal-specialist",
                    "kind": "LLM",
                    "transitions": [{"to": "validate"}],
                },
                {"key": "validate", "kind": "CODE", "transitions": []},
            ],
        }

        workflow = WorkflowDefinition.from_dict(payload)

        self.assertEqual(workflow.stage_count, 4)

    def test_loads_default_mmiv_workflow(self) -> None:
        path = Path("config/workflows/mmiv.default.json")
        workflow = WorkflowDefinition.from_dict(json.loads(path.read_text(encoding="utf-8")))
        self.assertEqual(workflow.version, "PIPE-MMIV@4.0")
        self.assertEqual(workflow.stage_count, 9)
        self.assertEqual(workflow.metadata["status"], "published")
        self.assertEqual(
            [stage.key for stage in workflow.stages if stage.kind.value == "LLM"],
            ["extract_identify", "diagnose_plan"],
        )

    def test_loads_dealer_workflow(self) -> None:
        path = Path("config/workflows/dealer.default.json")
        workflow = WorkflowDefinition.from_dict(json.loads(path.read_text(encoding="utf-8")))
        self.assertEqual(workflow.version, "DEALER-SAP@1.0")
        self.assertEqual(workflow.stage_count, 6)

    def test_configuration_requires_published_pipeline_for_execution(self) -> None:
        store = ConfigurationStore(Path("config"))
        self.assertEqual(store.workflow("PIPE-MMIV@4.0", require_published=True).entry_stage, "preflight")
        with self.assertRaisesRegex(PermissionError, "not published"):
            store.workflow("DEALER-SAP@1.0", require_published=True)
        with self.assertRaisesRegex(LookupError, "unknown workflow"):
            store.workflow("UNKNOWN@1", require_published=True)

    def test_rejects_cycle(self) -> None:
        payload = self.make_linear_workflow(2)
        payload["stages"][1]["transitions"] = [{"to": "stage-0"}]
        with self.assertRaisesRegex(WorkflowValidationError, "cycle"):
            WorkflowDefinition.from_dict(payload)

    def test_rejects_missing_transition_target(self) -> None:
        payload = self.make_linear_workflow(2)
        payload["stages"][0]["transitions"] = [{"to": "missing"}]
        with self.assertRaisesRegex(WorkflowValidationError, "missing stage"):
            WorkflowDefinition.from_dict(payload)

    def test_rejects_unreachable_stage(self) -> None:
        payload = self.make_linear_workflow(2)
        payload["stages"].append({"key": "orphan", "kind": "LLM", "transitions": []})
        with self.assertRaisesRegex(WorkflowValidationError, "unreachable"):
            WorkflowDefinition.from_dict(payload)


if __name__ == "__main__":
    unittest.main()
