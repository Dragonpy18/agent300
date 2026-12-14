import json
import re
import tempfile
import unittest
from pathlib import Path

from agent300.analysis import analyze_run
from agent300.database import SQLiteRunStore
from agent300.normalize_trace import normalize_file
from examples.poc_demo import search_fixture

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "examples/fixtures/poc-news-recorded.jsonl"


class PocTests(unittest.TestCase):
    def test_recording_is_real_completed_and_has_supported_error_evidence(self):
        document = normalize_file(FIXTURE, provider="openai", include_content=True)
        self.assertEqual(document["run"]["demo"]["kind"], "live")
        self.assertEqual(document["run"]["status"], "completed")
        self.assertTrue(document["run"]["trace_closed"])
        self.assertFalse(document["warnings"])
        report = analyze_run(document)
        self.assertIn("possible_retry", [f["category"] for f in report["findings"]])
        failed = [
            s
            for s in document["spans"]
            if s["attributes"].get("gen_ai.operation.name") == "execute_tool"
            and s["status"]["code"] == "ERROR"
        ]
        self.assertEqual(len(failed), 1)
        self.assertEqual(
            failed[0]["attributes"]["gen_ai.tool.call.arguments"], {"source_id": "cedar-library"}
        )
        self.assertIn("Error running tool", failed[0]["status"]["description"])
        self.assertNotIn("gen_ai.tool.call.result", failed[0]["attributes"])
        self.assertEqual(len(report["failure_summary"]["recovery_candidates"]), 1)

    def test_recording_content_is_opt_in_and_offline_import_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temp:
            store = SQLiteRunStore(Path(temp) / "demo.sqlite3")
            store.initialize()
            self.assertEqual(store.import_file(FIXTURE, provider="openai"), "inserted")
            self.assertEqual(store.import_file(FIXTURE, provider="openai"), "unchanged")
            row = store.list_runs()["runs"][0]
            public = store.get_run(row["id"])
            self.assertIsNone(public["run"]["content"])
            self.assertNotIn("gen_ai.tool.call.arguments", json.dumps(public))
            self.assertTrue(
                store.get_run(row["id"], include_content=True)["run"]["content"]["final_output"]
            )
        self.assertFalse(re.search(r"sk-[A-Za-z0-9_-]{15,}", FIXTURE.read_text()))

    def test_search_clearly_labels_fictional_sources(self):
        result = search_fixture("library AI")
        self.assertIn("not live web search", result["notice"])
        self.assertEqual(len(result["sources"]), 2)
        self.assertEqual({s["id"] for s in result["sources"]}, {"cedar-library", "agent-study"})


if __name__ == "__main__":
    unittest.main()
