#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from copilot.executor import MMIVExecutor
from copilot.llm import ReplayAdapter
from copilot.repository import Repository


ROOT = Path(__file__).resolve().parents[1]


def generate() -> dict:
    cases: list[dict] = []
    with tempfile.TemporaryDirectory() as directory:
        repository = Repository(f"sqlite:///{Path(directory) / 'evidence.db'}")
        repository.initialize()
        adapter = ReplayAdapter(root=ROOT)
        executor = MMIVExecutor(repository, adapter, project_root=ROOT)
        try:
            for number in range(1, 11):
                ticket_id = f"CH-{number:03d}"
                created = repository.create_run(ticket_id, "PIPE-MMIV@4.0", "evidence-generator")
                run = executor.execute(created["id"])
                trace = repository.get_trace(run["id"])
                result = run["result_json"]
                cases.append(
                    {
                        "ticket_id": ticket_id,
                        "status": run["status"],
                        "execution_mode": run["execution_mode"],
                        "rule": run["decision_json"]["rule"],
                        "outcome": run["decision_json"]["outcome"],
                        "stages": [
                            {"key": stage["stage_key"], "status": stage["status"], "attempt": stage["attempt"]}
                            for stage in trace["stages"]
                        ],
                        "llm_attempts": len(trace["llm_attempts"]),
                        "tool_calls": [call["tool_name"] for call in trace["tool_calls"]],
                        "source_ids": result["evidence"].get("source_ids", []),
                        "sap_write_executed": result["output"]["sap_write_executed"],
                        "cost_usd": run["cost_usd"],
                    }
                )
        finally:
            repository.engine.dispose()
    return {
        "evidence_version": "replay-evidence@1",
        "pipeline_version": "PIPE-MMIV@4.0",
        "case_count": len(cases),
        "all_terminal": all(case["status"] == "completed" for case in cases),
        "all_without_sap_write": all(not case["sap_write_executed"] for case in cases),
        "cases": cases,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate deterministic MM-IV replay evidence")
    parser.add_argument("--output", type=Path)
    arguments = parser.parse_args()
    payload = json.dumps(generate(), ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if arguments.output:
        arguments.output.parent.mkdir(parents=True, exist_ok=True)
        arguments.output.write_text(payload, encoding="utf-8")
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
