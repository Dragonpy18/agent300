"""Local capture adapter for openai-agents 0.24; no agent business logic."""

import json
import re
from pathlib import Path
from threading import Lock

from agents.tracing import TracingProcessor


def redact(value, secrets=()):
    """Defense in depth for known key values and recognizable OpenAI key strings."""
    if isinstance(value, str):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "[REDACTED]")
        return re.sub(r"sk-[A-Za-z0-9_-]{8,}", "[REDACTED]", value)
    if isinstance(value, dict):
        return {redact(k, secrets): redact(v, secrets) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v, secrets) for v in value]
    return value


def allowed_items(items):
    """Keep text and local function calls/results; don't dump arbitrary SDK objects."""
    if items is None or isinstance(items, str):
        return items, 0
    result, omitted = [], 0
    for original in items:
        item = original.model_dump(mode="json") if hasattr(original, "model_dump") else original
        kind = item.get("type", "message" if "role" in item else "")
        if kind == "message":
            content = item.get("content", [])
            if not isinstance(content, str):
                kept = []
                for part in content:
                    if part.get("type") in {"input_text", "output_text", "text"}:
                        kept.append({"type": part["type"], "text": part.get("text", "")})
                    elif part.get("type") == "refusal":
                        kept.append({"type": "refusal", "refusal": part.get("refusal", "")})
                    else:
                        omitted += 1
                content = kept
            result.append(
                {"type": "message", "role": item.get("role", "assistant"), "content": content}
            )
        elif kind == "function_call":
            result.append(
                {k: item[k] for k in ("type", "call_id", "name", "arguments") if k in item}
            )
        elif kind == "function_call_output":
            # Tool output can itself be multimodal; only string output is supported now.
            if isinstance(item.get("output"), str):
                result.append({k: item[k] for k in ("type", "call_id", "output") if k in item})
            else:
                omitted += 1
        else:
            omitted += 1  # No reasoning/encrypted blobs, images, or unknown items.
    return result, omitted


class JsonlTraceProcessor(TracingProcessor):
    def __init__(self, path: Path, *, capture_content=False, secrets=()):
        self.path, self.capture_content, self.secrets = path, capture_content, secrets
        self.lock = Lock()
        path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, event, data):
        if not self.capture_content:
            data = dict(data)
            for field in ("prompt", "instructions", "final_output"):
                data.pop(field, None)
            if data.get("error"):
                data["error"] = {
                    "type": data["error"].get("type"),
                    "message": "Error details omitted",
                }
        record = redact({"event": event, "data": data}, self.secrets)
        with self.lock, self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")

    def write(self, event, item):
        data = item.export()
        if data is None:
            return
        if not self.capture_content:
            # SDK exports can include tool content and error messages even without enrichment.
            data = dict(data)
            payload = dict(data.get("span_data") or {})
            for key in ("input", "output"):
                if key in payload:
                    payload[key] = None
            if payload:
                data["span_data"] = payload
            if data.get("error"):
                data["error"] = {"message": "Error details omitted", "data": {}}
        self.record(event, data)

    def on_trace_start(self, trace):
        self.write("trace_start", trace)

    def on_trace_end(self, trace):
        self.write("trace_end", trace)

    def on_span_start(self, span):
        self.write("span_start", span)

    def on_span_end(self, span):
        self.write("span_end", span)
        if self.capture_content and span.span_data.type == "response":
            payload = span.span_data
            response = payload.response
            inputs, input_omitted = allowed_items(payload.input)
            outputs, output_omitted = allowed_items(response.output if response else None)
            self.record(
                "model_content",
                {
                    "trace_id": span.trace_id,
                    "span_id": span.span_id,
                    "response_id": response.id if response else None,
                    "response_model": response.model if response else None,
                    "instructions": response.instructions
                    if response and isinstance(response.instructions, str)
                    else None,
                    "input": inputs,
                    "output": outputs,
                    "omitted_items": input_omitted + output_omitted,
                    "input_omitted_items": input_omitted,
                    "output_omitted_items": output_omitted,
                    "available": response is not None,
                    "boundary": "sdk_response_span",
                },
            )

    def shutdown(self):
        pass

    def force_flush(self):
        pass
