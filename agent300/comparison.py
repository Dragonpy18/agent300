"""Descriptive matching-run comparisons. No model calls, thresholds, or anomaly verdicts."""

import hashlib
import json
import math
from collections import Counter
from statistics import mean

from agent300.analysis import redacted
from agent300.run_store import summarize_run

VERSION = "agent300.comparison.v2"


def synthetic(document):
    run = document["run"]
    return (run.get("demo") or {}).get("kind") == "synthetic" or run.get(
        "project_id"
    ) == "agent300-analysis-demo"


def workload(document):
    """Conservative exact workload match; do not guess from task ID alone."""
    run = document["run"]
    content = run.get("content") or {}
    identity = tuple(
        run.get(k) for k in ("project_id", "agent_id", "task_definition_id", "configured_model")
    )
    if any(not v for v in identity):
        return None
    if not all(
        isinstance(content.get(k), str) and content[k].strip() for k in ("prompt", "instructions")
    ):
        return None
    evidence = set()
    tools = set()
    for span in document["spans"]:
        attrs = span["attributes"]
        if attrs.get("gen_ai.operation.name") != "execute_tool":
            continue
        name = attrs.get("gen_ai.tool.name")
        if not name:
            return None
        tools.add(name)
        if span["status"]["code"] == "ERROR":
            continue
        if not span["capture_complete"] or "gen_ai.tool.call.result" not in attrs:
            return None
        value = attrs["gen_ai.tool.call.result"]
        if value is None or redacted(value):
            return None
        evidence.add(json.dumps([name, value], sort_keys=True, ensure_ascii=False, allow_nan=False))
    key = [identity, content["prompt"], content["instructions"], sorted(tools), sorted(evidence)]
    if not evidence or redacted(key):
        return None
    return hashlib.sha256(json.dumps(key, ensure_ascii=False).encode()).hexdigest()


def numeric(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


def metrics(document):
    run = document["run"]
    usage = run["usage"]
    spans = document["spans"]
    summary = summarize_run(document, run["trace_id"], "")
    tokens = (
        usage["input_tokens"] + usage["output_tokens"]
        if usage.get("complete")
        and numeric(usage.get("input_tokens"))
        and numeric(usage.get("output_tokens"))
        else None
    )
    closed = run.get("trace_closed") and run.get("status") == "completed"
    return {
        "duration_ms": summary["duration_ms"] if closed and not synthetic(document) else None,
        "tokens": tokens,
        "model_calls": usage.get("model_spans") if closed else None,
        "tool_calls": sum(
            s["attributes"].get("gen_ai.operation.name") == "execute_tool" for s in spans
        )
        if closed
        else None,
        "call_errors": sum(
            s["attributes"].get("gen_ai.operation.name") in {"chat", "execute_tool"}
            and s["status"]["code"] == "ERROR"
            for s in spans
        )
        if closed
        else None,
    }


def compare_run(store, run_id, *, evaluations=None):
    selected = store.get_run(run_id, include_content=True)
    run = selected["run"]
    result = {
        "schema_version": VERSION,
        "trace_id": run["trace_id"],
        "source_sha256": selected.get("source", {}).get("sha256"),
        "status": "no_baseline",
        "reason": None,
        "baseline_count": 0,
        "baseline_run_ids": [],
        "selected_synthetic": synthetic(selected),
        "excluded": {},
        "metrics": [],
        "cohort_rule": "Completed recorded runs, regardless of date: same project, agent, task definition, configured model, exact prompt/instructions and distinct successful tool evidence.",
        "limitations": [
            "Descriptive differences only; no anomaly score or statistical significance.",
            "Small samples and related attempts may not represent normal behavior.",
            "Grounding percentages depend on claim extraction and judge reliability; claims have equal weight.",
            "Exact workload matching is conservative and may exclude semantically equivalent inputs.",
        ],
    }
    key = workload(selected)
    values = metrics(selected)
    baseline = []
    excluded = Counter()
    seen = set()
    eligible = key is not None and run["status"] == "completed" and run.get("trace_closed")
    if not eligible:
        result["reason"] = (
            "Comparable captured input, explicit identity and a completed run are required."
        )
    else:
        if not synthetic(selected):
            baseline.append((run_id, selected))
        for summary in store.list_runs()["runs"]:
            if summary["id"] == run_id:
                continue
            # Avoid reading unrelated private content from every project.
            if any(
                summary.get(k) != run.get(k)
                for k in ("project_id", "agent_id", "task_definition_id")
            ):
                excluded["different_task"] += 1
                continue
            try:
                doc = store.get_run(summary["id"], include_content=True)
            except (ValueError, KeyError, TypeError, OSError):
                excluded["unreadable"] += 1
                continue
            r = doc["run"]
            source = (doc.get("source") or {}).get("sha256")
            if (
                r["trace_id"] == run["trace_id"]
                or source
                and source == selected.get("source", {}).get("sha256")
            ):
                excluded["selected_or_duplicate_capture"] += 1
                continue
            if synthetic(doc):
                excluded["synthetic"] += 1
                continue
            if r["status"] != "completed" or not r.get("trace_closed"):
                excluded["not_completed"] += 1
                continue
            if workload(doc) != key:
                excluded["different_or_missing_workload"] += 1
                continue
            token = (r["trace_id"], source)
            if token in seen or any(
                r["trace_id"] == old[0] or source and source == old[1] for old in seen
            ):
                excluded["duplicate_capture"] += 1
                continue
            seen.add(token)
            baseline.append((summary["id"], doc))
        result["baseline_count"] = len(baseline)
        result["baseline_run_ids"] = [i for i, _ in baseline]
        result["status"] = "available" if baseline else "no_baseline"
        if not baseline:
            result["reason"] = "No matching recorded runs are available for comparison."
    result["excluded"] = dict(excluded)
    others = [metrics(doc) for _, doc in baseline]
    for name in values:
        samples = [v[name] for v in others if numeric(v[name])]
        current = values[name] if numeric(values[name]) else None
        average = mean(samples) if samples else None
        result["metrics"].append(
            {
                "key": name,
                "selected": current,
                "baseline_mean": average,
                "sample_count": len(samples),
                "delta": current - average if current is not None and average is not None else None,
                "relative_percent": 100 * (current - average) / average
                if current is not None and average is not None and average > 0
                else None,
            }
        )
    if evaluations:
        report = evaluations.latest(selected)
        result["groundedness"] = {
            "status": report["status"] if report else "not_evaluated",
            "summary": report.get("summary") if report else None,
        }
    return result
