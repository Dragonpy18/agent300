import copy
import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from agent300.analysis import analyze_run, canonical, validate_policies
from agent300.database import SQLiteRunStore
from agent300.normalize_trace import normalize_records
from agent300.run_store import FileRunStore
from agent300.viewer import make_handler
from examples.analysis_scenarios import build_scenario

POLICIES = {
    "tools": {
        "check_job_status": {"repeat_behavior": "polling"},
        "verify_inventory": {"repeat_behavior": "repeat_expected"},
    }
}


def scenario(name, content=True):
    return normalize_records(build_scenario(name), include_content=content)


def tools(document):
    return [
        s
        for s in document["spans"]
        if s["attributes"].get("gen_ai.operation.name") == "execute_tool"
    ]


class AnalysisTests(unittest.TestCase):
    def test_scenario_matrix(self):
        expected = {
            "normal": None,
            "redundant": "potentially_redundant",
            "retry": "possible_retry",
            "polling": "expected_polling",
            "repeated-failure": "repeated_failures",
            "intentional-repeat": "expected_repeat",
        }
        for name, category in expected.items():
            with self.subTest(name=name):
                report = analyze_run(scenario(name), policies=POLICIES)
                self.assertEqual(report["coverage"]["status"], "complete")
                if category is None:
                    self.assertEqual(report["findings"], [])
                else:
                    self.assertEqual(report["findings"][0]["category"], category)
                if name == "retry":
                    self.assertEqual(len(report["failure_summary"]["recovery_candidates"]), 1)
                    self.assertEqual(
                        report["failure_summary"]["recovery_candidates"][0]["later_outcome"],
                        "no_recorded_error",
                    )

    def test_missing_args_never_match_as_empty(self):
        doc = scenario("redundant", content=False)
        report = analyze_run(doc)
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["coverage"]["status"], "insufficient")
        self.assertEqual(len(report["coverage"]["missing_argument_span_ids"]), 3)
        report = analyze_run(scenario("retry", content=False))
        self.assertEqual(len(report["failure_summary"]["failed_tool_span_ids"]), 1)
        self.assertEqual(report["failure_summary"]["recovery_candidates"], [])

    def test_equivalence_preserves_types_lists_and_opaque_strings(self):
        self.assertEqual(canonical({"a": 1, "b": 2}), canonical('{"b":2,"a":1}'))
        self.assertNotEqual(canonical({"a": True}), canonical({"a": 1}))
        self.assertNotEqual(canonical([1, 2]), canonical([2, 1]))
        self.assertEqual(canonical("opaque"), canonical("opaque"))
        doc = scenario("intentional-repeat")
        calls = tools(doc)
        calls[0]["attributes"]["gen_ai.tool.call.arguments"] = {"a": 1, "b": 2}
        calls[1]["attributes"]["gen_ai.tool.call.arguments"] = '{"b":2,"a":1}'
        self.assertEqual(len(analyze_run(doc)["findings"]), 1)
        calls[1]["attributes"]["gen_ai.tool.call.arguments"] = {"a": 2, "b": 2}
        self.assertEqual(analyze_run(doc)["findings"], [])

    def test_other_agent_invocations_not_grouped(self):
        doc = scenario("intentional-repeat")
        agent = copy.deepcopy(doc["spans"][0])
        agent["span_id"] = "f" * 16
        doc["spans"].append(agent)
        tools(doc)[1]["parent_span_id"] = agent["span_id"]
        self.assertEqual(analyze_run(doc)["findings"], [])

    def test_policy_is_explicit_not_guessed(self):
        self.assertEqual(
            analyze_run(scenario("polling"))["findings"][0]["category"], "changing_results"
        )
        self.assertEqual(
            analyze_run(scenario("intentional-repeat"))["findings"][0]["category"],
            "potentially_redundant",
        )
        p = {"tools": {"lookup_record": {"repeat_behavior": "polling"}}}
        self.assertEqual(
            analyze_run(scenario("repeated-failure"), policies=p)["findings"][0]["category"],
            "repeated_failures",
        )
        for p in (
            {},
            {"tools": {"x": {"repeat_behavior": "guess"}}},
            {"tools": []},
            {"tools": {"x": {"extra": 1}}},
        ):
            with self.assertRaises(ValueError):
                validate_policies(p)

    def test_overlap_is_not_retry_or_wasted_elapsed_time(self):
        doc = scenario("retry")
        a, b = tools(doc)
        b["start_time_unix_nano"] = a["start_time_unix_nano"] + 1
        report = analyze_run(doc)
        self.assertEqual(report["findings"][0]["category"], "concurrent_repeat")
        self.assertTrue(report["findings"][0]["evidence"]["overlapping"])
        self.assertEqual(report["failure_summary"]["recovery_candidates"], [])
        self.assertNotIn("wasted_time", json.dumps(report))

    def test_incomplete_capture_does_not_claim_redundancy(self):
        doc = scenario("redundant")
        tools(doc)[0]["end_time_unix_nano"] = None
        tools(doc)[0]["capture_complete"] = False
        report = analyze_run(doc)
        self.assertEqual(report["coverage"]["status"], "partial")
        self.assertEqual(report["findings"][0]["category"], "repeated_calls")
        self.assertIsNone(report["findings"][0]["evidence"]["summed_tool_duration_ms"])

    def test_errors_encoded_in_output_not_assumed_success(self):
        doc = scenario("redundant")
        for s in tools(doc):
            s["attributes"]["gen_ai.tool.call.result"] = {"error": "application-level problem"}
        report = analyze_run(doc)
        self.assertEqual(report["failure_summary"]["failed_tool_span_ids"], [])
        self.assertIn(
            "No recorded span error does not establish application-level success.",
            report["limitations"],
        )
        self.assertNotIn("recovered", json.dumps(report))

    def test_missing_results_and_no_tools(self):
        doc = scenario("redundant")
        for s in tools(doc):
            s["attributes"].pop("gen_ai.tool.call.result")
        self.assertEqual(analyze_run(doc)["findings"][0]["category"], "repeated_calls")
        doc["spans"] = []
        self.assertEqual(analyze_run(doc)["coverage"]["status"], "not_applicable")

    def test_evidence_links_determinism_and_no_content_leak(self):
        doc = scenario("redundant")
        for s in tools(doc):
            s["attributes"]["gen_ai.tool.call.arguments"] = {"secret": "PRIVATE_VALUE"}
            s["attributes"]["gen_ai.tool.call.result"] = "PRIVATE_RESULT"
        original = copy.deepcopy(doc)
        report = analyze_run(doc)
        self.assertEqual(doc, original)
        doc["spans"].reverse()
        self.assertEqual(report, analyze_run(doc))
        text = json.dumps(report)
        self.assertNotIn("PRIVATE_VALUE", text)
        self.assertNotIn("PRIVATE_RESULT", text)
        self.assertTrue(
            set(report["findings"][0]["span_ids"]) <= {s["span_id"] for s in doc["spans"]}
        )

    def test_scope_gaps_and_propagated_errors(self):
        doc = scenario("redundant")
        tools(doc)[0]["parent_span_id"] = "e" * 16
        report = analyze_run(doc)
        self.assertEqual(report["coverage"]["status"], "partial")
        self.assertEqual(len(report["coverage"]["unresolved_scope_span_ids"]), 1)
        doc = scenario("retry")
        doc["spans"][0]["status"]["code"] = "ERROR"
        report = analyze_run(doc)
        self.assertEqual(len(report["failure_summary"]["failed_tool_span_ids"]), 1)

    def test_redaction_is_not_matching_evidence(self):
        doc = scenario("redundant")
        for span in tools(doc):
            span["attributes"]["gen_ai.tool.call.arguments"] = {"token": "[REDACTED]"}
        report = analyze_run(doc)
        self.assertEqual(report["coverage"]["status"], "insufficient")
        self.assertEqual(report["findings"], [])
        doc = scenario("redundant")
        for span in tools(doc):
            span["attributes"]["gen_ai.tool.call.result"] = "[REDACTED]"
        self.assertEqual(analyze_run(doc)["findings"][0]["category"], "repeated_calls")

    def test_no_agent_scope_is_not_assumed(self):
        doc = scenario("redundant")
        doc["spans"][0]["attributes"].pop("gen_ai.operation.name")
        self.assertEqual(analyze_run(doc)["coverage"]["status"], "insufficient")
        self.assertEqual(analyze_run(doc)["findings"], [])

    def test_schema(self):
        from jsonschema import Draft202012Validator

        path = Path(__file__).resolve().parents[1] / "schemas/analysis.schema.json"
        validator = Draft202012Validator(json.loads(path.read_text()))
        for name in (
            "normal",
            "redundant",
            "retry",
            "polling",
            "repeated-failure",
            "intentional-repeat",
        ):
            for content in (False, True):
                validator.validate(analyze_run(scenario(name, content), policies=POLICIES))

    def test_both_stores_and_analysis_display_separation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "synthetic.jsonl"
            path.write_text("".join(json.dumps(r) + "\n" for r in build_scenario("redundant")))
            db = SQLiteRunStore(root / "runs.sqlite3")
            db.initialize()
            db.import_file(path)
            for store in (FileRunStore(root), db):
                run_id = store.list_runs()["runs"][0]["id"]
                server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store))
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    base = f"http://127.0.0.1:{server.server_port}/api/runs/{run_id}/analysis"
                    for suffix, coverage in [
                        ("", "complete"),
                        ("?content=0", "complete"),
                        ("?metadata_only=1", "insufficient"),
                    ]:
                        with urllib.request.urlopen(base + suffix) as response:
                            report = json.load(response)
                        self.assertEqual(report["coverage"]["status"], coverage)
                        self.assertNotIn("fixture-1", json.dumps(report))
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join()


if __name__ == "__main__":
    unittest.main()
