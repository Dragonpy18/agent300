"""Translate the supported text/function subset to pinned OTel message shapes."""

import json


def decoded(value):
    try:
        return json.loads(value) if isinstance(value, str) else value
    except json.JSONDecodeError:
        return value


def messages(items, *, output=False):
    if items is None:
        return None
    if isinstance(items, str):
        return [{"role": "user", "parts": [{"type": "text", "content": items}]}]
    result = []
    for item in items:
        kind = item.get("type", "message")
        if kind == "message":
            content = item.get("content", [])
            if isinstance(content, str):
                parts = [{"type": "text", "content": content}]
            else:
                parts = []
                for part in content:
                    if part.get("type") in {"input_text", "output_text", "text"}:
                        parts.append({"type": "text", "content": part["text"]})
                    elif part.get("type") == "refusal":
                        parts.append({"type": "openai.refusal", "content": part["refusal"]})
            result.append({"role": item.get("role", "assistant"), "parts": parts})
        elif kind == "function_call":
            part = {
                "type": "tool_call",
                "name": item["name"],
                "arguments": decoded(item.get("arguments")),
            }
            if item.get("call_id"):
                part["id"] = item["call_id"]
            result.append({"role": "assistant", "parts": [part]})
        elif kind == "function_call_output":
            part = {"type": "tool_call_response", "response": decoded(item["output"])}
            if item.get("call_id"):
                part["id"] = item["call_id"]
            result.append({"role": "tool", "parts": [part]})
    if output and result:
        # Responses API has one candidate, potentially several function/message items.
        result = [
            {
                "role": "assistant",
                "parts": [part for message in result for part in message["parts"]],
            }
        ]
    return result
