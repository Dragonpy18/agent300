"""Offline OpenAI Agents adapter producing agent300 JSON, not OTLP."""

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

from agent300.identity import validate_identity
from agent300.model_messages import messages

CONVENTIONS_COMMIT = "633cbb060b16b1487ea2dcd23c4307edc1a03f01"


def mapped_id(source_id, size, trace_id=""):
    """Namespace IDs; never truncate the SDK's 24-hex span IDs directly."""
    value = f"agent300:openai-agents:v1:{trace_id}:{source_id}"
    result = hashlib.sha256(value.encode()).hexdigest()[:size]
    return result if int(result, 16) else "0" * (size - 1) + "1"


def timestamp_ns(value):
    if value is None:
        return None
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.utcoffset() is None:
        raise ValueError("Timestamps must include a timezone")
    epoch = datetime.fromisoformat("1970-01-01T00:00:00+00:00")
    delta = moment - epoch
    return ((delta.days * 86400 + delta.seconds) * 1000000 + delta.microseconds) * 1000


def decode_content(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value  # Preserve Python repr/plain text; never eval it.
    return value


def read_records(path):
    records = []
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{number}: invalid JSON") from exc
        if (
            not isinstance(record, dict)
            or not isinstance(record.get("data"), dict)
            or not isinstance(record.get("event"), str)
        ):
            raise ValueError(f"{path}:{number}: expected event string and data object")
        records.append(record)
    return records


def normalize_records(records, *, provider=None, include_content=False, include_raw=False):
    """Single-trace adapter. No agent-specific business logic or API calls."""
    ids = set()
    for record in records:
        event, data = record["event"], record["data"]
        value = data.get("id") if event.startswith("trace_") else data.get("trace_id")
        if value:
            ids.add(value)
    if len(ids) != 1:
        raise ValueError("Expected exactly one source trace ID")
    source_trace_id = ids.pop()
    trace_id = mapped_id(source_trace_id, 32)
    spans, indices, ended = {}, {}, set()
    start, end, trace_data = {}, {}, {}
    content_records = {}
    for index, record in enumerate(records):
        event, data = record["event"], record["data"]
        if event in {"span_start", "span_end"}:
            sid = data.get("id")
            if not isinstance(sid, str) or not sid:
                raise ValueError("Span requires a nonempty source ID")
            indices.setdefault(sid, []).append(index)
            # End snapshots win even when callback records arrive out of order.
            if event == "span_end" or sid not in ended:
                spans[sid] = data
            if event == "span_end":
                ended.add(sid)
        elif event == "model_content":
            sid = data.get("span_id")
            if sid in content_records:
                raise ValueError("Duplicate model content for one span")
            content_records[sid] = (data, index)
        elif event == "run_start":
            start = data
        elif event == "run_end":
            end = data
        elif event in {"trace_start", "trace_end"}:
            trace_data = data
    for sid in content_records:
        if sid not in spans or spans[sid].get("span_data", {}).get("type") != "response":
            raise ValueError("Model content references an unknown/non-response span")
    # Reject cycles; preserve missing parents as external/unobserved references.
    for sid in spans:
        seen, current = set(), sid
        while current in spans:
            if current in seen:
                raise ValueError("Cyclic source span hierarchy")
            seen.add(current)
            current = spans[current].get("parent_id")
    agents = [s for s in spans.values() if s.get("span_data", {}).get("type") == "agent"]
    warnings = []
    if not start:
        warnings.append("Legacy trace: run metadata and model configuration unavailable.")
    if not end:
        warnings.append(
            "Run outcome unknown: no run_end record; trace closure is not proof of success."
        )
    if provider is None:
        warnings.append(
            "Provider not captured: supply --provider when known; SDK identity alone is insufficient."
        )
    normalized = []
    for sid, source in spans.items():
        data = source.get("span_data", {})
        kind = data.get("type", "unknown")
        attrs = {"agent300.source.span_id": sid, "agent300.source.span_type": kind}
        name, span_kind = data.get("name", kind), "INTERNAL"
        if kind == "agent":
            attrs["gen_ai.operation.name"] = "invoke_agent"
            if data.get("name"):
                attrs["gen_ai.agent.name"] = data["name"]
            name = "invoke_agent" + (" " + data["name"] if data.get("name") else "")
        elif kind in {"response", "generation"}:
            span_kind = "CLIENT"
            # Responses is an API type, not a GenAI operation name.
            operation = "chat"
            attrs["gen_ai.operation.name"] = operation
            content, content_index = content_records.get(sid, ({}, None))
            if content:
                attrs["agent300.content.available"] = content.get("available", False)
                attrs["agent300.content.omitted_items"] = content.get("omitted_items", 0)
                for direction in ("input", "output"):
                    field = direction + "_omitted_items"
                    if field in content:
                        value = content[field]
                        if type(value) is not int or value < 0:
                            raise ValueError("Omission counts must be nonnegative integers")
                        attrs["agent300.content." + field] = value
                if content.get("response_model"):
                    attrs["gen_ai.response.model"] = content["response_model"]
                if include_content:
                    for field, key in [
                        ("input", "gen_ai.input.messages"),
                        ("output", "gen_ai.output.messages"),
                    ]:
                        converted = messages(content.get(field), output=field == "output")
                        if converted is not None:
                            attrs[key] = converted
                    if content.get("instructions") is not None:
                        attrs["gen_ai.system_instructions"] = [
                            {"type": "text", "content": content["instructions"]}
                        ]
            model = data.get("model")
            if not model and len(agents) == 1:
                model = start.get("model")
                if model:
                    attrs["agent300.model.source"] = "single_agent_run_configuration"
            if model:
                attrs["gen_ai.request.model"] = model
            if provider:
                attrs["gen_ai.provider.name"] = provider
                if provider == "openai":
                    attrs["openai.api.type"] = (
                        "responses" if kind == "response" else "chat_completions"
                    )
            if data.get("response_id"):
                attrs["gen_ai.response.id"] = data["response_id"]
            name = operation + (" " + model if model else "")
            usage = data.get("usage") or {}
            for field in ("input_tokens", "output_tokens"):
                value = usage.get(field)
                if value is not None:
                    if type(value) is not int or value < 0:
                        raise ValueError("Token counts must be nonnegative integers")
                    attrs[f"gen_ai.usage.{field}"] = value
            details = [
                ("input_tokens_details", "cached_tokens", "cache_read.input_tokens"),
                ("input_tokens_details", "cache_write_tokens", "cache_write.input_tokens"),
                ("output_tokens_details", "reasoning_tokens", "reasoning.output_tokens"),
            ]
            for group, key, target in details:
                value = (usage.get(group) or {}).get(key)
                if value is not None:
                    if type(value) is not int or value < 0:
                        raise ValueError("Token counts must be nonnegative integers")
                    attrs[f"gen_ai.usage.{target}"] = value
        elif kind == "function":
            attrs["gen_ai.operation.name"] = "execute_tool"
            if data.get("name"):
                attrs["gen_ai.tool.name"] = data["name"]
            attrs["gen_ai.tool.type"] = "function"
            name = "execute_tool" + (" " + data["name"] if data.get("name") else "")
            if include_content:
                for field, target in [("input", "arguments"), ("output", "result")]:
                    if data.get(field) is not None and not (
                        field == "output" and source.get("error")
                    ):
                        attrs[f"gen_ai.tool.call.{target}"] = decode_content(data[field])
        else:
            attrs["agent300.framework.operation"] = data.get("name", kind)
            # SDK task/turn wrappers do not prove a composable GenAI workflow.
        error = source.get("error")
        status = {"code": "UNSET", "description": None}
        if error:
            attrs["error.type"] = "_OTHER"
            status = {
                "code": "ERROR",
                "description": error.get("message") if include_content else None,
            }
        begun, finished = (
            timestamp_ns(source.get("started_at")),
            timestamp_ns(source.get("ended_at")),
        )
        if begun is not None and finished is not None and finished < begun:
            raise ValueError("Span end precedes start")
        parent = source.get("parent_id")
        if parent and parent not in spans:
            warnings.append(f"Unobserved parent for span {sid}; reference retained.")
        normalized.append(
            {
                "trace_id": trace_id,
                "span_id": mapped_id(sid, 16, source_trace_id),
                "parent_span_id": mapped_id(parent, 16, source_trace_id) if parent else None,
                "name": name,
                "kind": span_kind,
                "start_time_unix_nano": begun,
                "end_time_unix_nano": finished,
                "status": status,
                "attributes": attrs,
                "events": [],
                "source_record_indices": indices[sid]
                + ([content_records[sid][1]] if sid in content_records else []),
                "capture_complete": sid in ended and finished is not None,
            }
        )
    totals = {}
    for field in ("input_tokens", "output_tokens"):
        values = [
            s["attributes"][f"gen_ai.usage.{field}"]
            for s in normalized
            if f"gen_ai.usage.{field}" in s["attributes"]
        ]
        totals[field] = sum(values) if values else None
    model_count = sum(s["kind"] == "CLIENT" for s in normalized)
    observed = sum(
        "gen_ai.usage.input_tokens" in s["attributes"]
        and "gen_ai.usage.output_tokens" in s["attributes"]
        for s in normalized
    )
    run = {
        **validate_identity(start),
        "trace_id": trace_id,
        "source_trace_id": source_trace_id,
        "name": trace_data.get("workflow_name"),
        "status": end.get("status", "unknown"),
        "trace_closed": any(r["event"] == "trace_end" for r in records),
        "configured_model": start.get("model"),
        "start_time_unix_nano": timestamp_ns(start.get("started_at")),
        "end_time_unix_nano": timestamp_ns(end.get("ended_at")),
        "usage": {
            **totals,
            "model_spans": model_count,
            "model_spans_with_usage": observed,
            "complete": model_count > 0
            and observed == model_count
            and all(s["capture_complete"] for s in normalized if s["kind"] == "CLIENT"),
        },
        "content": None,
        "error": None,
    }
    if start.get("demo") is not None:
        demo = start["demo"]
        if (
            not isinstance(demo, dict)
            or set(demo) != {"kind", "scenario", "based_on_trace_id"}
            or demo["kind"] not in {"live", "synthetic"}
            or not isinstance(demo["scenario"], str)
            or not demo["scenario"].strip()
            or (
                demo["based_on_trace_id"] is not None
                and not isinstance(demo["based_on_trace_id"], str)
            )
        ):
            raise ValueError("Invalid explicit demo provenance")
        run["demo"] = dict(demo)
    if include_content:
        run["content"] = {
            key: value
            for key, value in {
                "prompt": start.get("prompt"),
                "instructions": start.get("instructions"),
                "final_output": end.get("final_output"),
            }.items()
            if value is not None
        }
        run["error"] = end.get("error")
    elif end.get("error"):
        run["error"] = {"type": end["error"].get("type"), "message": None}
    if run["status"] not in {"completed", "failed", "cancelled", "unknown"}:
        raise ValueError("Unsupported run status")
    return {
        "schema_version": "agent300.normalized.v1",
        "conventions": {
            "repository": "open-telemetry/semantic-conventions-genai",
            "commit": CONVENTIONS_COMMIT,
            "stability": "development",
        },
        "source": {"adapter": "openai-agents", "record_count": len(records)},
        "run": run,
        "spans": normalized,
        "evaluations": [],
        "warnings": warnings,
        "raw_records": records if include_raw else None,
    }


def normalize_file(path, **options):
    result = normalize_records(read_records(path), **options)
    result["source"]["file_name"] = path.name
    result["source"]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument(
        "--provider", help="Known inference provider, e.g. openai; never guessed from SDK"
    )
    parser.add_argument(
        "--include-content",
        action="store_true",
        help="Include captured prompts, answers, tool payloads, and error messages",
    )
    parser.add_argument(
        "--include-raw",
        action="store_true",
        help="Embed ALL original records, including content regardless of --include-content",
    )
    parser.add_argument(
        "--output", type=Path, help="Write a new JSON file; never overwrite an existing file"
    )
    args = parser.parse_args()
    try:
        result = normalize_file(
            args.path,
            provider=args.provider,
            include_content=args.include_content,
            include_raw=args.include_raw,
        )
        output = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8") as stream:
                stream.write(output)
        else:
            print(output, end="")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.exit(1, f"Cannot normalize trace: {exc}\n")
