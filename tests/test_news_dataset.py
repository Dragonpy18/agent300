import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

import jsonschema

from agent300.analysis import analyze_run
from agent300.groundedness import prepare_input
from agent300.normalize_trace import normalize_records
from agent300.run_store import summarize_run
from examples.news_dataset import IDENTITY, VARIANTS, backup_database, build_variant

ROOT = Path(__file__).resolve().parents[1]


class NewsDatasetTests(unittest.TestCase):
    def base(self):
        records = [
            json.loads(line)
            for line in (ROOT / "tests/fixtures/content-success.jsonl").read_text().splitlines()
        ]
        start = next(r["data"] for r in records if r["event"] == "run_start")
        start.update(**IDENTITY, task_instance_id="one-occurrence")
        return records

    def test_variants_share_task_and_are_explicitly_synthetic(self):
        base = self.base()
        original = json.dumps(base)
        schema = json.loads((ROOT / "schemas/normalized_trace.schema.json").read_text())
        for scenario in VARIANTS:
            records = build_variant(base, scenario, batch="test")
            doc = normalize_records(records, include_content=True)
            jsonschema.validate(doc, schema)
            self.assertEqual(doc["run"]["task_definition_id"], "demo-news-digest")
            self.assertEqual(doc["run"]["task_instance_id"], "one-occurrence")
            self.assertEqual(doc["run"]["demo"]["kind"], "synthetic")
            self.assertEqual(doc["run"]["demo"]["scenario"], scenario)
            self.assertNotEqual(
                doc["run"]["source_trace_id"], doc["run"]["demo"]["based_on_trace_id"]
            )
            self.assertTrue(prepare_input(doc)["sources"])
            self.assertEqual(summarize_run(doc, "id", "file")["demo"], doc["run"]["demo"])
        self.assertEqual(json.dumps(base), original)

    def test_constructed_tool_findings_are_expected(self):
        expected = {
            "redundant-calls": ["potentially_redundant"],
            "recovered-retry": ["possible_retry"],
            "repeated-failures-recovered": ["repeated_failures"],
            "unsupported-fact": [],
            "contradicted-fact": [],
        }
        for scenario, categories in expected.items():
            doc = normalize_records(
                build_variant(self.base(), scenario, batch="test"), include_content=True
            )
            self.assertEqual([f["category"] for f in analyze_run(doc)["findings"]], categories)

    def test_public_projection_retains_provenance_without_text(self):
        doc = normalize_records(build_variant(self.base(), "unsupported-fact", batch="test"))
        self.assertIsNone(doc["run"]["content"])
        self.assertEqual(doc["run"]["demo"]["scenario"], "unsupported-fact")
        self.assertNotIn("ten librarians", json.dumps(doc))

    def test_backup_preserves_original_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "original.sqlite3"
            backup = Path(temp) / "backup.sqlite3"
            with sqlite3.connect(path) as conn:
                conn.execute("CREATE TABLE sample(value)")
                conn.execute("INSERT INTO sample VALUES (?)", ("keep",))
            backup_database(path, backup)
            for source in (path, backup):
                with sqlite3.connect(source) as conn:
                    self.assertEqual(conn.execute("SELECT value FROM sample").fetchone()[0], "keep")


if __name__ == "__main__":
    unittest.main()
