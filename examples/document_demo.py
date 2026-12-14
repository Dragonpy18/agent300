"""Run three real document Q&A cases; append/import/evaluate without resetting the news DB."""

import argparse
import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from dotenv import load_dotenv

from agent300.analysis import analyze_run
from agent300.database import SQLiteRunStore
from agent300.groundedness import ROOT, EvaluationStore, OpenAIJudge, evaluate_run
from agent300.normalize_trace import normalize_file
from examples.document_agent import CASES, run_document_case


async def build_demo(db):
    load_dotenv(ROOT / ".env")
    model = os.getenv("GROUNDEDNESS_MODEL") or os.getenv("OPENAI_MODEL")
    if not model:
        raise ValueError("Configure OPENAI_MODEL or GROUNDEDNESS_MODEL")
    batch = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:6]
    store = SQLiteRunStore(db)
    store.initialize()
    evaluations = EvaluationStore()
    results = []
    manifest = ROOT / "data" / f"document-demo-{batch}.json"
    for case, config in CASES.items():
        path = await run_document_case(
            case, capture_content=True, instance=f"document-{batch}-{case}"
        )
        store.import_file(path)
        document = normalize_file(path, include_content=True)
        report = evaluate_run(document, OpenAIJudge(model), model=model)
        evaluations.save(report)
        rules = analyze_run(document)
        item = {
            "case": case,
            "expected_behavior": config["expected"],
            "run_id": document["run"]["trace_id"],
            "source_file": str(path.relative_to(ROOT)),
            "actual_answer": document["run"]["content"]["final_output"],
            "groundedness_status": report["status"],
            "groundedness": report["summary"],
            "reason": report["reason"],
            "rule_categories": [f["category"] for f in rules["findings"]],
            "evaluation_id": report["evaluation_id"],
        }
        results.append(item)
        manifest.write_text(
            json.dumps({"batch": batch, "db": str(db), "cases": results}, indent=2) + "\n"
        )
        print(json.dumps(item), flush=True)
    print("Document demo manifest: " + str(manifest), flush=True)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "data/agent300.sqlite3")
    args = parser.parse_args()
    asyncio.run(build_demo(args.db))
