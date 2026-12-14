import copy
import json
import unittest
from pathlib import Path

from agent300.normalize_trace import normalize_file, normalize_records, read_records, timestamp_ns

FIXTURES = Path(__file__).parent / "fixtures"


class NormalizeTests(unittest.TestCase):
    def load(self, name="success"):
        return read_records(FIXTURES / f"{name}.jsonl")

    def test_all_saved_runs_and_relationships(self):
        for name, status, inputs, outputs in [
            ("success", "completed", 291, 86),
            ("failure", "failed", 90, 15),
            ("legacy", "unknown", 291, 87),
        ]:
            with self.subTest(name=name):
                raw = self.load(name)
                output = normalize_records(
                    raw, provider="openai", include_content=True, include_raw=True
                )
                self.assertEqual(output["run"]["status"], status)
                self.assertEqual(output["run"]["usage"]["input_tokens"], inputs)
                self.assertEqual(output["run"]["usage"]["output_tokens"], outputs)
                self.assertEqual(output["raw_records"], raw)
                self.assertTrue(output["run"]["usage"]["complete"])
                by_id = {s["span_id"]: s for s in output["spans"]}
                self.assertEqual(len(by_id), len(output["spans"]))
                for span in output["spans"]:
                    self.assertRegex(span["trace_id"], r"^[0-9a-f]{32}$")
                    self.assertRegex(span["span_id"], r"^[0-9a-f]{16}$")
                    self.assertTrue(int(span["span_id"], 16))
                    if span["parent_span_id"]:
                        self.assertIn(span["parent_span_id"], by_id)
                self.assertEqual(
                    normalize_records(
                        raw, provider="openai", include_content=True, include_raw=True
                    ),
                    output,
                )

    def test_operations_and_configured_model_provenance(self):
        output = normalize_records(self.load(), provider="openai")
        attrs = [s["attributes"] for s in output["spans"]]
        models = [a for a in attrs if a.get("gen_ai.operation.name") == "chat"]
        self.assertEqual(len(models), 2)
        for a in models:
            self.assertEqual(a["openai.api.type"], "responses")
            self.assertEqual(a["gen_ai.request.model"], "gpt-6-luna")
            self.assertNotIn("gen_ai.response.model", a)
        self.assertTrue(any(a.get("gen_ai.operation.name") == "invoke_agent" for a in attrs))
        self.assertTrue(any(a.get("gen_ai.operation.name") == "execute_tool" for a in attrs))
        self.assertFalse(any(a.get("gen_ai.operation.name") == "invoke_workflow" for a in attrs))

    def test_content_and_raw_are_opt_in(self):
        raw = self.load()
        output = normalize_records(raw)
        text = json.dumps(output)
        self.assertNotIn("Give me a brief summary", text)
        self.assertNotIn("fictional library", text)
        self.assertIsNone(output["raw_records"])
        self.assertIsNone(output["run"]["content"])
        self.assertNotIn("gen_ai.provider.name", text)
        included = normalize_records(raw, include_content=True)
        self.assertIn("Give me a brief summary", included["run"]["content"]["prompt"])
        tool = next(s for s in included["spans"] if s["attributes"].get("gen_ai.tool.name"))
        self.assertEqual(tool["attributes"]["gen_ai.tool.call.arguments"], {})
        self.assertIsInstance(tool["attributes"]["gen_ai.tool.call.result"], str)

    def test_error_status_not_inferred_from_completion(self):
        failed = normalize_records(self.load("failure"))
        errors = [s for s in failed["spans"] if s["status"]["code"] == "ERROR"]
        self.assertEqual(len(errors), 2)
        self.assertTrue(all(s["attributes"]["error.type"] == "_OTHER" for s in errors))
        completed = normalize_records(self.load())
        self.assertTrue(all(s["status"]["code"] == "UNSET" for s in completed["spans"]))
        legacy = normalize_records(self.load("legacy"))
        self.assertEqual(legacy["run"]["status"], "unknown")
        self.assertIsNone(legacy["run"]["configured_model"])

    def test_partial_and_reordered_snapshots(self):
        raw = self.load()
        partial = [r for r in raw if r["event"] not in {"span_end", "run_end", "trace_end"}]
        output = normalize_records(partial)
        self.assertFalse(output["run"]["usage"]["complete"])
        self.assertIsNone(output["run"]["usage"]["input_tokens"])
        self.assertTrue(all(not s["capture_complete"] for s in output["spans"]))
        original = normalize_records(raw)["spans"]
        reordered = normalize_records(list(reversed(raw)))["spans"]
        for span in original + reordered:
            span.pop("source_record_indices")  # Positions legitimately change when reordered.
        self.assertEqual(
            sorted(original, key=lambda s: s["span_id"]),
            sorted(reordered, key=lambda s: s["span_id"]),
        )

    def test_reject_mixed_traces_and_cycles(self):
        raw = self.load()
        extra = {"event": "trace_start", "data": {"id": "other"}}
        with self.assertRaisesRegex(ValueError, "exactly one"):
            normalize_records(raw + [extra])
        raw = copy.deepcopy(raw)
        for record in raw:
            if record["event"].startswith("span_"):
                record["data"]["parent_id"] = record["data"]["id"]
        with self.assertRaisesRegex(ValueError, "Cyclic"):
            normalize_records(raw)

    def test_missing_parent_and_unknown_type(self):
        raw = self.load()
        raw = [
            r
            for r in raw
            if r["event"] not in {"span_start", "span_end"} or r["data"]["parent_id"] is not None
        ]
        output = normalize_records(raw)
        self.assertTrue(any("Unobserved parent" in warning for warning in output["warnings"]))
        source = next(r for r in raw if r["event"] == "span_end")
        source["data"]["span_data"] = {"type": "future_sdk_operation"}
        output = normalize_records(raw)
        self.assertTrue(
            any(
                s["attributes"]["agent300.source.span_type"] == "future_sdk_operation"
                for s in output["spans"]
            )
        )

    def test_timestamp_precision_and_invalid_time(self):
        self.assertEqual(timestamp_ns("1970-01-01T00:00:00.123456Z"), 123456000)
        with self.assertRaises(ValueError):
            timestamp_ns("2026-11-04T00:00:00")

    def test_json_schema(self):
        from jsonschema import Draft202012Validator

        schema = json.loads(
            (
                Path(__file__).resolve().parents[1] / "schemas" / "normalized_trace.schema.json"
            ).read_text()
        )
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        for name in ("success", "failure", "legacy"):
            for content in (False, True):
                output = normalize_records(
                    self.load(name), provider="openai", include_content=content
                )
                validator.validate(output)
        invalid = normalize_records(self.load())
        invalid["spans"][0]["span_id"] = "not-a-valid-span-id"
        self.assertTrue(list(validator.iter_errors(invalid)))

    def test_source_file_fingerprint(self):
        output = normalize_file(FIXTURES / "success.jsonl")
        self.assertRegex(output["source"]["sha256"], "^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()
