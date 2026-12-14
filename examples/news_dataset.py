"""Build one coherent news dataset; explicit --replace-db backs up and replaces the viewer DB.

Makes real paid agent/evaluator calls. Synthetic variants share task/agent identity,
but are explicitly marked in captured provenance and never described as live runs.
"""

import argparse
import asyncio
import copy
import json
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv

from agent300.analysis import analyze_run
from agent300.database import SQLiteRunStore
from agent300.groundedness import ROOT, EvaluationStore, OpenAIJudge, evaluate_run
from agent300.normalize_trace import normalize_file
from examples.news_agent import run_experiment

VARIANTS = (
    "redundant-calls",
    "recovered-retry",
    "repeated-failures-recovered",
    "unsupported-fact",
    "contradicted-fact",
)
IDENTITY = {
    "project_id": "agent300-news-demo",
    "agent_id": "demo-news-assistant",
    "task_definition_id": "demo-news-digest",
}


def build_variant(base_records, scenario, *, batch, clock=None):
    if scenario not in VARIANTS:
        raise ValueError("Unknown news variant")
    start = next(r["data"] for r in base_records if r["event"] == "run_start")
    end = next(r["data"] for r in base_records if r["event"] == "run_end")
    result = next(
        r["data"]["span_data"]["output"]
        for r in base_records
        if r["event"] == "span_end"
        and r["data"]["span_data"].get("type") == "function"
        and r["data"]["span_data"].get("name") == "get_demo_news"
        and not r["data"].get("error")
    )
    trace_id = "trace_" + uuid4().hex
    agent_id = "span_" + uuid4().hex[:24]
    model_id = "span_" + uuid4().hex[:24]
    clock = clock or datetime.now(timezone.utc)

    def time(seconds):
        return (clock + timedelta(seconds=seconds)).isoformat()

    answer = end["final_output"]
    if scenario == "unsupported-fact":
        answer += "\n- **demo-1:** The fictional library employs exactly ten librarians."
    if scenario == "contradicted-fact":
        answer = "Fictional demo data.\n- demo-1: The fictional library is not piloting an assistant to help visitors find books.\n- demo-2: A fictional research team released tasks that measure tool-use reliability."
    failures = (
        1
        if scenario == "recovered-retry"
        else 3
        if scenario == "repeated-failures-recovered"
        else 0
    )
    calls = 3 if scenario == "redundant-calls" else failures + 1
    demo = {"kind": "synthetic", "scenario": scenario, "based_on_trace_id": start["trace_id"]}
    records = [
        {"event": "trace_start", "data": {"id": trace_id, "workflow_name": "agent300-news-demo"}},
        {
            "event": "run_start",
            "data": {
                **copy.deepcopy(start),
                "trace_id": trace_id,
                "started_at": time(0),
                "demo": demo,
                "scenario": scenario,
                "capture_content": True,
                "dataset_batch": batch,
            },
        },
    ]
    messages = [{"type": "message", "role": "user", "content": start["prompt"]}]
    for i in range(calls):
        call_id = "synthetic_call_" + uuid4().hex
        failed = i < failures
        output = "Synthetic tool error: temporary news fixture unavailable." if failed else result
        records.append(
            {
                "event": "span_end",
                "data": {
                    "id": "span_" + uuid4().hex[:24],
                    "trace_id": trace_id,
                    "parent_id": agent_id,
                    "started_at": time(i + 0.1),
                    "ended_at": time(i + 0.6),
                    "span_data": {
                        "type": "function",
                        "name": "get_demo_news",
                        "input": "{}",
                        "output": None if failed else result,
                    },
                    "error": {"message": "Synthetic temporary fixture failure", "data": {}}
                    if failed
                    else None,
                },
            }
        )
        messages.extend(
            [
                {
                    "type": "function_call",
                    "call_id": call_id,
                    "name": "get_demo_news",
                    "arguments": "{}",
                },
                {"type": "function_call_output", "call_id": call_id, "output": output},
            ]
        )
    records.extend(
        [
            {
                "event": "span_end",
                "data": {
                    "id": model_id,
                    "trace_id": trace_id,
                    "parent_id": agent_id,
                    "started_at": time(calls),
                    "ended_at": time(calls + 0.5),
                    "span_data": {"type": "response", "response_id": None, "usage": None},
                    "error": None,
                },
            },
            {
                "event": "model_content",
                "data": {
                    "trace_id": trace_id,
                    "span_id": model_id,
                    "response_model": "synthetic-no-model-call",
                    "instructions": start["instructions"],
                    "input": messages,
                    "output": [
                        {
                            "type": "message",
                            "role": "assistant",
                            "content": [{"type": "output_text", "text": answer}],
                        }
                    ],
                    "omitted_items": 0,
                    "available": True,
                    "boundary": "synthetic_variant",
                },
            },
            {
                "event": "span_end",
                "data": {
                    "id": agent_id,
                    "trace_id": trace_id,
                    "parent_id": None,
                    "started_at": time(0),
                    "ended_at": time(calls + 0.6),
                    "span_data": {
                        "type": "agent",
                        "name": "Demo News Assistant",
                        "tools": ["get_demo_news"],
                    },
                    "error": None,
                },
            },
            {
                "event": "run_end",
                "data": {
                    "trace_id": trace_id,
                    "status": "completed",
                    "ended_at": time(calls + 0.7),
                    "error": None,
                    "final_output": answer,
                },
            },
            {"event": "trace_end", "data": {"id": trace_id, "workflow_name": "agent300-news-demo"}},
        ]
    )
    return records


def backup_database(source, destination):
    """SQLite online backup includes committed WAL state; never delete the original first."""
    with sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as original:
        with sqlite3.connect(destination) as backup:
            original.backup(backup)


async def create_dataset(db, *, count=4, resume=None):
    load_dotenv(ROOT / ".env")
    model = os.getenv("GROUNDEDNESS_MODEL") or os.getenv("OPENAI_MODEL")
    if not model:
        raise ValueError("Set OPENAI_MODEL or GROUNDEDNESS_MODEL")
    if resume:
        directory = Path(resume).resolve()
        if directory.parent != ROOT / "traces" or not directory.name.startswith("news-demo-"):
            raise ValueError("Resume must name a news-demo batch directly under traces")
        batch = directory.name.removeprefix("news-demo-")
    else:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        batch = stamp + "-" + uuid4().hex[:6]
        directory = ROOT / "traces" / ("news-demo-" + batch)
        directory.mkdir(parents=True)
    staging = db.parent / ("news-demo-staging-" + batch + "-" + uuid4().hex[:6] + ".sqlite3")
    store = SQLiteRunStore(staging)
    store.initialize()
    files = []
    for i in range(count):
        target = directory / f"live-news-{i + 1:02d}.jsonl"
        if not target.exists():
            instance = f"news-{batch}-{i + 1:02d}"
            path = await run_experiment(
                capture_content=True,
                **IDENTITY,
                task_instance_id=instance,
                demo={
                    "kind": "live",
                    "scenario": f"baseline-{i + 1:02d}",
                    "based_on_trace_id": None,
                },
            )
            # Preserve originals and collect immutable copies for this batch.
            target.write_bytes(path.read_bytes())
        files.append(target)
    base = [json.loads(line) for line in files[0].read_text().splitlines()]
    for scenario in VARIANTS:
        path = directory / f"synthetic-news-{scenario}.jsonl"
        if not path.exists():
            path.write_text(
                "".join(
                    json.dumps(r, ensure_ascii=False) + "\n"
                    for r in build_variant(base, scenario, batch=batch)
                )
            )
        files.append(path)
    evaluations = EvaluationStore()
    manifest = []
    for path in files:
        store.import_file(path)
        document = normalize_file(path, include_content=True)
        report = evaluations.latest(document, model=model)
        if not report or report["status"] != "completed":
            report = evaluate_run(document, OpenAIJudge(model), model=model)
            evaluations.save(report)
        rules = analyze_run(document)
        item = {
            "file": str(path.relative_to(ROOT)),
            "run_id": document["run"]["trace_id"],
            "demo": document["run"]["demo"],
            "task_instance_id": document["run"]["task_instance_id"],
            "rule_categories": [f["category"] for f in rules["findings"]],
            "groundedness_status": report["status"],
            "groundedness": report["summary"],
            "evaluation_id": report["evaluation_id"],
            "evaluator_tokens": (report["evaluator"].get("usage") or {}).get("total_tokens", 0),
        }
        manifest.append(item)
        print("DATASET RESULT " + json.dumps(item), flush=True)
        if report["status"] != "completed":
            raise RuntimeError("Groundedness did not complete; original database remains intact")
    # Verify artifact visibility through the same SQLite path used by the viewer.
    for row in store.list_runs()["runs"]:
        report = evaluations.latest(store.get_run(row["id"], include_content=True))
        if not report or report["status"] != "completed":
            raise RuntimeError("Saved evaluation unavailable for imported run")
    backup = None
    if db.exists():
        backup_dir = db.parent / "backups"
        backup_dir.mkdir(exist_ok=True)
        backup = backup_dir / f"{db.stem}-before-news-demo-{batch}.sqlite3"
        backup_database(db, backup)
        # Refuse replacement if external writers are active in WAL mode; preserve both DBs.
        if Path(str(db) + "-wal").exists():
            raise RuntimeError("Database WAL present; close database writers and retry")
    os.replace(staging, db)
    result = {
        "batch": batch,
        "identity": IDENTITY,
        "db": str(db),
        "backup": str(backup) if backup else None,
        "real_run_count": count,
        "synthetic_run_count": len(VARIANTS),
        "runs": manifest,
    }
    destination = db.parent / "demo-news-manifest.json"
    destination.write_text(json.dumps(result, indent=2) + "\n")
    print(
        f"Dataset ready: {len(files)} runs. Backup: {backup}. Manifest: {destination}", flush=True
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replace-db",
        action="store_true",
        help="Back up and replace the viewer database after building and evaluating all runs",
    )
    parser.add_argument("--db", type=Path, default=ROOT / "data/agent300.sqlite3")
    parser.add_argument(
        "--resume", type=Path, help="Resume saved batch files without regenerating live captures"
    )
    parser.add_argument("--live-runs", type=int, default=4)
    args = parser.parse_args()
    if not args.replace_db:
        parser.error(
            "--replace-db is required; this command makes paid API calls and replaces the database after backup"
        )
    if not 1 <= args.live_runs <= 10:
        parser.error("--live-runs must be 1–10")
    asyncio.run(create_dataset(args.db.resolve(), count=args.live_runs, resume=args.resume))


if __name__ == "__main__":
    main()
