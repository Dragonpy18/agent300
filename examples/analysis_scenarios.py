"""Deterministic synthetic traces for validating analysis; no model/API calls."""

import argparse
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCENARIOS = ("normal", "redundant", "retry", "polling", "repeated-failure", "intentional-repeat")


def build_scenario(name):
    if name not in SCENARIOS:
        raise ValueError("Unknown scenario")
    trace_id = (
        "trace_" + hashlib.sha256(("synthetic-analysis-v1:" + name).encode()).hexdigest()[:32]
    )
    agent_id = "span_" + hashlib.sha256((name + ":agent").encode()).hexdigest()[:24]
    clock = datetime(2026, 11, 12, 15, tzinfo=timezone.utc)

    def time(seconds):
        return (clock + timedelta(seconds=seconds)).isoformat()

    tool = (
        "check_job_status"
        if name == "polling"
        else "verify_inventory"
        if name == "intentional-repeat"
        else "lookup_record"
    )
    calls = (
        1 if name == "normal" else 3 if name in {"redundant", "polling", "repeated-failure"} else 2
    )
    records = [
        {
            "event": "trace_start",
            "data": {"id": trace_id, "workflow_name": f"Synthetic scenario: {name}"},
        },
        {
            "event": "run_start",
            "data": {
                "trace_id": trace_id,
                "started_at": time(0),
                "project_id": "agent300-analysis-demo",
                "agent_id": "synthetic-tools",
                "task_definition_id": f"synthetic-{name}",
                "task_instance_id": "fixture-v1",
                "prompt": f"SYNTHETIC TEST DATA: {name}; no live agent or model was run.",
                "synthetic": True,
            },
        },
    ]
    agent = {
        "id": agent_id,
        "trace_id": trace_id,
        "parent_id": None,
        "started_at": time(0),
        "ended_at": time(calls + 1),
        "span_data": {"type": "agent", "name": f"Synthetic · {name}"},
        "error": None,
    }
    records.append({"event": "span_end", "data": agent})
    for i in range(calls):
        failed = name == "repeated-failure" or name == "retry" and i == 0
        result = {"state": ["queued", "running", "done"][i]} if name == "polling" else {"value": 42}
        records.append(
            {
                "event": "span_end",
                "data": {
                    "id": "span_" + hashlib.sha256((name + str(i)).encode()).hexdigest()[:24],
                    "trace_id": trace_id,
                    "parent_id": agent_id,
                    "started_at": time(i + 0.1),
                    "ended_at": time(i + 0.3),
                    "span_data": {
                        "type": "function",
                        "name": tool,
                        "input": json.dumps({"record_id": "fixture-1"}),
                        "output": None if failed else json.dumps(result),
                    },
                    "error": {"message": "Synthetic tool failure", "data": {}} if failed else None,
                },
            }
        )
    records.extend(
        [
            {
                "event": "run_end",
                "data": {
                    "trace_id": trace_id,
                    "ended_at": time(calls + 1),
                    "status": "failed" if name == "repeated-failure" else "completed",
                    "final_output": None
                    if name == "repeated-failure"
                    else "SYNTHETIC example finished.",
                    "error": {"type": "SyntheticError", "message": "Synthetic failure sequence"}
                    if name == "repeated-failure"
                    else None,
                },
            },
            {
                "event": "trace_end",
                "data": {"id": trace_id, "workflow_name": f"Synthetic scenario: {name}"},
            },
        ]
    )
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "traces/analysis-demo",
    )
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for scenario in SCENARIOS:
        path = args.output_dir / f"synthetic-{scenario}.jsonl"
        payload = "".join(json.dumps(r) + "\n" for r in build_scenario(scenario))
        if path.exists():
            if path.read_text() != payload:
                raise SystemExit(f"Refusing to overwrite changed file: {path}")
            print(f"unchanged: {path.name}")
        else:
            with path.open("x") as stream:
                stream.write(payload)
            print(f"created: {path.name}")
    print("Synthetic fixtures only; no model calls were made.")
