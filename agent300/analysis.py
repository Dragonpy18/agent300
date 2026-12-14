"""Deterministic within-run tool repetition and failure analysis; no model calls."""

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from agent300.normalize_trace import normalize_file

ANALYZER_VERSION = "agent300.tool-analysis.v1"
BEHAVIORS = {"unspecified", "polling", "repeat_expected", "retry_expected"}


def validate_policies(policies=None):
    if policies is None:
        return {}
    if (
        not isinstance(policies, dict)
        or set(policies) - {"tools"}
        or not isinstance(policies.get("tools"), dict)
    ):
        raise ValueError("Policy must be an object containing a tools object")
    result = {}
    for tool, policy in policies["tools"].items():
        if (
            not isinstance(tool, str)
            or not tool
            or not isinstance(policy, dict)
            or set(policy) != {"repeat_behavior"}
        ):
            raise ValueError("Each named tool policy requires only repeat_behavior")
        if policy["repeat_behavior"] not in BEHAVIORS:
            raise ValueError("Unsupported repeat_behavior")
        result[tool] = policy["repeat_behavior"]
    return result


def canonical(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            pass
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )


def redacted(value):
    if isinstance(value, str):
        return "[REDACTED]" in value
    if isinstance(value, dict):
        return any(redacted(k) or redacted(v) for k, v in value.items())
    if isinstance(value, list):
        return any(redacted(v) for v in value)
    return False


def analyze_run(document, *, policies=None):
    """Consume normalized v1 data only. Never mutate it or interpret text errors."""
    tool_policies = validate_policies(policies)
    spans = document["spans"]
    by_id = {s["span_id"]: s for s in spans}
    tools = [s for s in spans if s["attributes"].get("gen_ai.operation.name") == "execute_tool"]
    failures = [s for s in tools if s["status"]["code"] == "ERROR"]
    groups = defaultdict(list)
    missing_args, incomplete, unresolved = [], [], []

    def scope(span):
        seen, current = set(), span
        while current:
            sid = current["span_id"]
            if sid in seen:
                return None
            seen.add(sid)
            if current["attributes"].get("gen_ai.operation.name") == "invoke_agent":
                return sid
            parent = current.get("parent_span_id")
            if parent is None:
                return None  # No established agent invocation: don't merge unrelated roots.
            if parent not in by_id:
                return None
            current = by_id[parent]

    def closed(span):
        begin, end = span.get("start_time_unix_nano"), span.get("end_time_unix_nano")
        return bool(
            span.get("capture_complete") and begin is not None and end is not None and end >= begin
        )

    for span in tools:
        sid, attrs = span["span_id"], span["attributes"]
        if not closed(span):
            incomplete.append(sid)
        if (
            "gen_ai.tool.call.arguments" not in attrs
            or attrs["gen_ai.tool.call.arguments"] is None
            or redacted(attrs["gen_ai.tool.call.arguments"])
        ):
            missing_args.append(sid)
            continue
        context = scope(span)
        name = attrs.get("gen_ai.tool.name")
        if context is None or not name:
            unresolved.append(sid)
            continue
        try:
            arguments = canonical(attrs["gen_ai.tool.call.arguments"])
        except (TypeError, ValueError):
            missing_args.append(sid)
            continue
        groups[(context, name, arguments)].append(span)

    def sort_key(span):
        return (
            span.get("start_time_unix_nano") is None,
            span.get("start_time_unix_nano") or 0,
            span["span_id"],
        )

    findings, recovery = [], []
    for (_, name, _), calls in sorted(groups.items()):
        calls.sort(key=sort_key)
        if len(calls) < 2:
            continue
        ordered = all(closed(s) for s in calls)
        overlap = ordered and any(
            a["end_time_unix_nano"] > b["start_time_unix_nano"]
            for i, a in enumerate(calls)
            for b in calls[i + 1 :]
        )
        errors = sum(s["status"]["code"] == "ERROR" for s in calls)
        behavior = tool_policies.get(name, "unspecified")
        results = [s["attributes"].get("gen_ai.tool.call.result") for s in calls]
        comparison = "unavailable"
        if not errors and all(result is not None and not redacted(result) for result in results):
            try:
                comparison = (
                    "identical" if len({canonical(r) for r in results}) == 1 else "different"
                )
            except (TypeError, ValueError):
                pass
        retries = []
        for failed in calls:
            if failed["status"]["code"] != "ERROR" or not closed(failed):
                continue
            later = next(
                (
                    s
                    for s in calls
                    if s["span_id"] != failed["span_id"]
                    and closed(s)
                    and s["start_time_unix_nano"] >= failed["end_time_unix_nano"]
                ),
                None,
            )
            if later:
                retries.append(
                    {
                        "failed_span_id": failed["span_id"],
                        "later_span_id": later["span_id"],
                        "later_outcome": "recorded_error"
                        if later["status"]["code"] == "ERROR"
                        else "no_recorded_error",
                    }
                )
        recovery.extend(retries)
        category, severity, title = "repeated_calls", "info", "Repeated matching tool calls"
        if errors >= 2:
            category, severity, title = (
                "repeated_failures",
                "warning",
                "Matching calls repeatedly failed",
            )
        elif retries:
            category, title = "possible_retry", "Possible retry after a recorded failure"
        elif overlap:
            category, title = "concurrent_repeat", "Overlapping matching tool calls"
        elif ordered and not errors and behavior == "polling":
            category, title = "expected_polling", "Repetition matches a declared polling policy"
        elif ordered and not errors and behavior == "repeat_expected":
            category, title = "expected_repeat", "Repetition matches a declared repeat policy"
        elif ordered and not errors and comparison == "identical":
            category, severity, title = (
                "potentially_redundant",
                "warning",
                "Potentially redundant matching calls",
            )
        elif ordered and not errors and comparison == "different":
            category, title = "changing_results", "Matching calls returned different results"
        duration = (
            sum((s["end_time_unix_nano"] - s["start_time_unix_nano"]) / 1e6 for s in calls)
            if ordered
            else None
        )
        description = f"{len(calls)} calls to {name} used equivalent captured arguments; {errors} had recorded span errors."
        description += {
            "identical": " Captured results were identical.",
            "different": " Captured results changed.",
            "unavailable": "",
        }[comparison]
        if not ordered:
            description += (
                " Some timing is incomplete; sequence conclusions are limited to closed calls."
            )
        if overlap:
            description += " Calls overlap; summed tool time is not elapsed run time."
        if behavior != "unspecified":
            description += f" Developer policy: {behavior}."
        ids = [s["span_id"] for s in calls]
        finding_id = hashlib.sha256(
            (ANALYZER_VERSION + document["run"]["trace_id"] + "".join(ids)).encode()
        ).hexdigest()[:16]
        findings.append(
            {
                "id": finding_id,
                "category": category,
                "severity": severity,
                "title": title,
                "description": description,
                "tool_name": name,
                "span_ids": ids,
                "policy": behavior,
                "evidence": {
                    "call_count": len(calls),
                    "recorded_errors": errors,
                    "result_comparison": comparison,
                    "timing_complete": ordered,
                    "overlapping": bool(overlap),
                    "summed_tool_duration_ms": duration,
                },
            }
        )
    comparable = sum(len(calls) for calls in groups.values())
    coverage = (
        "not_applicable"
        if not tools
        else "insufficient"
        if not comparable
        else "partial"
        if missing_args or incomplete or unresolved
        else "complete"
    )
    return {
        "schema_version": "agent300.analysis.v1",
        "analyzer_version": ANALYZER_VERSION,
        "trace_id": document["run"]["trace_id"],
        "source_sha256": document.get("source", {}).get("sha256"),
        "run_status": document["run"]["status"],
        "coverage": {
            "status": coverage,
            "tool_calls": len(tools),
            "comparable_argument_calls": comparable,
            "missing_argument_span_ids": sorted(missing_args),
            "incomplete_span_ids": sorted(incomplete),
            "unresolved_scope_span_ids": sorted(unresolved),
        },
        "findings": sorted(findings, key=lambda f: f["span_ids"][0]),
        "failure_summary": {
            "failed_tool_span_ids": sorted(s["span_id"] for s in failures),
            "failed_model_span_ids": sorted(
                s["span_id"]
                for s in spans
                if s["attributes"].get("gen_ai.operation.name") == "chat"
                and s["status"]["code"] == "ERROR"
            ),
            "recovery_candidates": sorted(recovery, key=lambda r: r["failed_span_id"]),
        },
        "limitations": [
            "Matches exact normalized tool names and JSON-equivalent arguments within one agent invocation.",
            "No recorded span error does not establish application-level success.",
            "Possible retries are inferred from ordered matching calls, not recorded retry intent.",
            "No claim of wasted time, correctness, or groundedness is made.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, help="Raw JSONL or normalized JSON")
    parser.add_argument(
        "--include-content",
        action="store_true",
        help="Analyze captured arguments/results in JSONL; report never includes raw content",
    )
    parser.add_argument("--provider")
    parser.add_argument("--policies", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        document = (
            normalize_file(args.path, provider=args.provider, include_content=args.include_content)
            if args.path.suffix == ".jsonl"
            else json.loads(args.path.read_text())
        )
        policies = json.loads(args.policies.read_text()) if args.policies else None
        result = analyze_run(document, policies=policies)
        encoded = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
        if args.output:
            with args.output.open("x") as stream:
                stream.write(encoded)
        else:
            print(encoded, end="")
    except (ValueError, KeyError, TypeError, OSError) as exc:
        parser.exit(1, f"Cannot analyze run: {exc}\n")


if __name__ == "__main__":
    main()
