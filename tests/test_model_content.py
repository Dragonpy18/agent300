import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from agents.tracing import ResponseSpanData
from jsonschema import Draft202012Validator

from agent300.model_messages import messages
from agent300.normalize_trace import normalize_records, read_records
from agent300.telemetry import JsonlTraceProcessor, allowed_items

ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = ROOT / "tests" / "schemas"


class FakeSpan:
    trace_id = "trace_test"
    span_id = "span_test"

    def __init__(self, response):
        self.span_data = ResponseSpanData(
            response=response, input=[{"role": "user", "content": "hello"}]
        )

    def export(self):
        return {
            "id": self.span_id,
            "trace_id": self.trace_id,
            "parent_id": None,
            "span_data": self.span_data.export(),
            "error": None,
        }


def response():
    return SimpleNamespace(
        id="resp_test",
        model="returned-model",
        instructions="Be concise",
        output=[
            {
                "type": "function_call",
                "name": "lookup",
                "call_id": "call_1",
                "arguments": '{"q":"hello"}',
            },
            {"type": "reasoning", "encrypted_content": "DO_NOT_CAPTURE"},
        ],
    )


class ContentTests(unittest.TestCase):
    def capture(self, enabled=True, response_value=True):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "run.jsonl"
            processor = JsonlTraceProcessor(
                path, capture_content=enabled, secrets=("my-secret-value",)
            )
            processor.record("trace_start", {"id": "trace_test"})
            processor.record("run_start", {"trace_id": "trace_test", "prompt": "private prompt"})
            processor.on_span_end(FakeSpan(response() if response_value else None))
            return read_records(path)

    def test_links_to_existing_span_and_preserves_export(self):
        raw = self.capture()
        content = next(r["data"] for r in raw if r["event"] == "model_content")
        self.assertEqual(content["span_id"], "span_test")
        self.assertEqual(content["omitted_items"], 1)
        self.assertEqual(content["input_omitted_items"], 0)
        self.assertEqual(content["output_omitted_items"], 1)
        self.assertNotIn("DO_NOT_CAPTURE", json.dumps(raw))
        normalized = normalize_records(raw, include_content=True)
        self.assertEqual(len(normalized["spans"]), 1)
        attrs = normalized["spans"][0]["attributes"]
        self.assertEqual(attrs["gen_ai.response.model"], "returned-model")
        self.assertEqual(attrs["gen_ai.output.messages"][0]["parts"][0]["id"], "call_1")
        self.assertNotIn("gen_ai.input.messages", normalize_records(raw)["spans"][0]["attributes"])
        self.assertNotIn(
            "input", next(r["data"] for r in raw if r["event"] == "span_end")["span_data"]
        )

    def test_off_omits_all_content_paths(self):
        raw = self.capture(enabled=False)
        self.assertFalse(any(r["event"] == "model_content" for r in raw))
        self.assertNotIn("private prompt", json.dumps(raw))
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "trace"
            processor = JsonlTraceProcessor(p)
            processor.write(
                "span_end",
                SimpleNamespace(
                    export=lambda: {
                        "span_data": {
                            "type": "function",
                            "input": "private args",
                            "output": "private result",
                        },
                        "error": {"message": "private error", "data": {}},
                    }
                ),
            )
            processor.record(
                "run_end",
                {
                    "final_output": "private answer",
                    "error": {"type": "Error", "message": "private exception"},
                },
            )
            self.assertNotIn("private", p.read_text())

    def test_credentials_redacted_even_with_opt_in(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "trace"
            processor = JsonlTraceProcessor(p, capture_content=True, secrets=("my-secret-value",))
            processor.record(
                "model_content",
                {"input": ["my-secret-value", "sk-proj-abcdefghijklmnop"], "output": "safe"},
            )
            text = p.read_text()
            self.assertNotIn("my-secret-value", text)
            self.assertNotIn("sk-proj-", text)
            self.assertIn("[REDACTED]", text)

    def test_failure_never_fabricates_response(self):
        content = next(
            r["data"] for r in self.capture(response_value=False) if r["event"] == "model_content"
        )
        self.assertFalse(content["available"])
        self.assertIsNone(content["output"])
        self.assertIsNone(content["response_model"])

    def test_parallel_calls_join_by_id_not_order(self):
        raw = self.capture()
        other = json.loads(json.dumps(raw[-1]))
        other["data"]["span_id"] = "span_other"
        other["data"]["output"] = [
            {"type": "message", "role": "assistant", "content": "second answer"}
        ]
        span = json.loads(json.dumps(next(r for r in raw if r["event"] == "span_end")))
        span["data"]["id"] = "span_other"
        raw.insert(0, other)
        raw.append(span)
        out = normalize_records(raw, include_content=True)
        by_source = {s["attributes"]["agent300.source.span_id"]: s for s in out["spans"]}
        self.assertEqual(
            by_source["span_other"]["attributes"]["gen_ai.output.messages"][0]["parts"][0][
                "content"
            ],
            "second answer",
        )
        self.assertEqual(
            by_source["span_test"]["attributes"]["gen_ai.output.messages"][0]["parts"][0]["name"],
            "lookup",
        )

    def test_duplicate_and_orphan_content_rejected(self):
        raw = self.capture()
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            normalize_records(raw + [raw[-1]])
        raw[-1]["data"]["span_id"] = "missing"
        with self.assertRaisesRegex(ValueError, "unknown"):
            normalize_records(raw)

    def test_supported_messages_validate_against_upstream_schemas(self):
        items = [
            {"role": "user", "content": "hello"},
            {"type": "function_call", "call_id": "call_1", "name": "lookup", "arguments": "{}"},
            {"type": "function_call_output", "call_id": "call_1", "output": "result"},
            {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "answer"}],
            },
        ]
        for mode, name in [(False, "input"), (True, "output")]:
            schema = json.loads((SCHEMAS / f"gen-ai-{name}-messages.json").read_text())
            Draft202012Validator(schema).validate(messages(items, output=mode))
        schema = json.loads((SCHEMAS / "gen-ai-system-instructions.json").read_text())
        Draft202012Validator(schema).validate([{"type": "text", "content": "Be concise"}])

    def test_live_fixture_contains_tool_evidence_and_final_answer(self):
        raw = read_records(ROOT / "tests/fixtures/content-success.jsonl")
        out = normalize_records(raw, provider="openai", include_content=True)
        models = [s for s in out["spans"] if s["kind"] == "CLIENT"]
        self.assertEqual(len(models), 2)
        first, second = [s["attributes"] for s in models]
        self.assertEqual(first["gen_ai.output.messages"][0]["parts"][0]["type"], "tool_call")
        self.assertTrue(
            any(
                p["type"] == "tool_call_response"
                for m in second["gen_ai.input.messages"]
                for p in m["parts"]
            )
        )
        self.assertTrue(
            any(p["type"] == "text" for m in second["gen_ai.output.messages"] for p in m["parts"])
        )
        for attrs in (first, second):
            for field, name in [
                ("gen_ai.input.messages", "input"),
                ("gen_ai.output.messages", "output"),
            ]:
                Draft202012Validator(
                    json.loads((SCHEMAS / f"gen-ai-{name}-messages.json").read_text())
                ).validate(attrs[field])
            Draft202012Validator(
                json.loads((SCHEMAS / "gen-ai-system-instructions.json").read_text())
            ).validate(attrs["gen_ai.system_instructions"])
        self.assertTrue(all(s["capture_complete"] for s in models))

    def test_unknown_and_multimodal_payloads_omitted(self):
        result, omitted = allowed_items(
            [
                {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_image", "image_url": "secret-url"}],
                },
                {"type": "future_operation", "private": "secret"},
            ]
        )
        self.assertEqual(omitted, 2)
        self.assertNotIn("secret", json.dumps(result))


if __name__ == "__main__":
    unittest.main()
