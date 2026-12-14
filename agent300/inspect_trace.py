"""Read an agent300 JSONL trace without making API requests."""

import argparse
import json
from datetime import datetime
from pathlib import Path


def inspect_run(path, *, show_model_content=False):
    records = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if line.strip():
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{number}: invalid JSON: {exc.msg}") from exc
    spans = {}
    start, end = {}, {}
    trace_finished = False
    for record in records:
        event, data = record["event"], record["data"]
        if event in {"span_start", "span_end"} and data:
            spans[data["id"]] = data
        elif event == "run_start":
            start = data
        elif event == "run_end":
            end = data
        elif event == "trace_end":
            trace_finished = True
    lines = [
        f"File: {path.name}",
        f"Model: {start.get('model', 'not captured (legacy trace)')}",
        f"Status: {end.get('status', 'unknown; no run_end record')}",
        f"Trace closed: {trace_finished}",
        f"Prompt: {start.get('prompt', 'not captured')}",
        "Execution:",
    ]
    visited = set()

    def visit(span, depth):
        if span["id"] in visited:
            return
        visited.add(span["id"])
        data = span["span_data"]
        label = data.get("name", data["type"])
        duration = "unfinished"
        if span.get("ended_at") and span.get("started_at"):
            duration = f"{(datetime.fromisoformat(span['ended_at']) - datetime.fromisoformat(span['started_at'])).total_seconds():.4f}s"
        prefix = "  " * depth
        lines.append(f"{prefix}- {label} [{data['type']}] {duration}")
        if data["type"] == "function":
            lines.append(f"{prefix}  Input: {data.get('input')}")
            lines.append(f"{prefix}  Output: {data.get('output')}")
        if span.get("error"):
            lines.append(f"{prefix}  ERROR: {json.dumps(span['error'])}")
        for child in spans.values():
            if child.get("parent_id") == span["id"]:
                visit(child, depth + 1)

    for span in spans.values():
        if span.get("parent_id") not in spans:
            visit(span, 0)
    for span in spans.values():
        if span["id"] not in visited:
            lines.append("Warning: disconnected/cyclic parent relationship")
            visit(span, 0)
    # Count usage only on model spans; parents repeat the same usage.
    model_spans = [
        s["span_data"]
        for s in spans.values()
        if s["span_data"]["type"] in {"response", "generation"}
    ]
    usages = [s["usage"] for s in model_spans if s.get("usage")]
    inputs = sum(u.get("input_tokens", 0) for u in usages)
    outputs = sum(u.get("output_tokens", 0) for u in usages)
    lines.append(f"Model spans: {len(model_spans)}; usage captured for {len(usages)}")
    lines.append(
        f"Tokens (model spans only): input={inputs}, output={outputs}, total={inputs + outputs}"
    )
    if end.get("error"):
        lines.append(f"Run error: {json.dumps(end['error'])}")
    content_records = [r["data"] for r in records if r["event"] == "model_content"]
    lines.append(f"Model content records: {len(content_records)}")
    if show_model_content:
        for content in content_records:
            lines.append(f"Model content for {content['span_id']}:")
            lines.append(json.dumps(content, indent=2, ensure_ascii=False))
    lines.append(f"Final answer: {end.get('final_output', 'not captured')}")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument(
        "--show-model-content",
        action="store_true",
        help="Print captured per-call inputs/outputs when present",
    )
    args = parser.parse_args()
    try:
        print(inspect_run(args.path, show_model_content=args.show_model_content))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Cannot inspect trace: {exc}\n")
