import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from agent300.database import SQLiteRunStore
from agent300.identity import validate_identity
from agent300.normalize_trace import normalize_file, read_records
from agent300.viewer import browser_json, make_handler

FIXTURES = Path(__file__).parent / "fixtures"


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = SQLiteRunStore(self.root / "runs.sqlite3")
        self.db.initialize()

    def tearDown(self):
        self.temp.cleanup()

    def test_schema_idempotence_and_duplicate_import(self):
        self.db.initialize()
        path = FIXTURES / "content-success.jsonl"
        self.assertEqual(self.db.import_file(path, provider="openai"), "inserted")
        self.assertEqual(self.db.import_file(path, provider="openai"), "unchanged")
        self.assertEqual(len(self.db.list_runs()["runs"]), 1)
        with sqlite3.connect(self.db.path) as c:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0], 1)

    def test_content_projection_and_durability(self):
        path = FIXTURES / "content-success.jsonl"
        self.db.import_file(path, provider="openai")
        run_id = self.db.list_runs()["runs"][0]["id"]
        reopened = SQLiteRunStore(self.db.path)
        self.assertEqual(reopened.get_run(run_id), normalize_file(path, provider="openai"))
        self.assertEqual(
            reopened.get_run(run_id, include_content=True),
            normalize_file(path, provider="openai", include_content=True),
        )
        self.assertNotIn("gen_ai.input.messages", json.dumps(reopened.get_run(run_id)))
        self.assertIsNone(reopened.get_run(run_id, include_content=True)["raw_records"])
        self.assertIsInstance(
            browser_json(reopened.get_run(run_id))["run"]["start_time_unix_nano"], str
        )

    def test_multiple_runs_share_definition_and_instance(self):
        identity = {
            "project_id": "agent300",
            "agent_id": "news",
            "task_definition_id": "daily-digest",
            "task_instance_id": "digest-2026-11-12",
        }
        for name in ["success", "failure"]:
            self.db.import_file(FIXTURES / f"{name}.jsonl", **identity)
        self.assertEqual(len(self.db.list_runs(task_definition_id="daily-digest")["runs"]), 2)
        self.assertEqual(len(self.db.list_runs(task_instance_id="digest-2026-11-12")["runs"]), 2)
        self.assertEqual(len(self.db.list_runs(project_id="other")["runs"]), 0)
        self.assertEqual(len(self.db.list_runs(task_definition_id="' OR 1=1 --")["runs"]), 0)

    def test_legacy_stays_ungrouped_and_unknown(self):
        self.db.import_file(FIXTURES / "legacy.jsonl")
        summary = self.db.list_runs()["runs"][0]
        self.assertEqual(summary["status"], "unknown")
        for key in ("project_id", "agent_id", "task_definition_id", "task_instance_id"):
            self.assertIsNone(summary[key])

    def test_explicit_backfill_preserved_and_conflict_rejected(self):
        path = FIXTURES / "success.jsonl"
        self.db.import_file(path)
        self.assertEqual(self.db.import_file(path, task_definition_id="daily-digest"), "updated")
        self.db.import_file(path)
        self.assertEqual(self.db.list_runs()["runs"][0]["task_definition_id"], "daily-digest")
        with self.assertRaisesRegex(ValueError, "conflicts"):
            self.db.import_file(path, task_definition_id="other")
        self.assertEqual(len(self.db.list_runs()["runs"]), 1)

    def test_recorded_identity_and_invalid_identity(self):
        records = read_records(FIXTURES / "success.jsonl")
        start = next(r["data"] for r in records if r["event"] == "run_start")
        start.update(project_id="p", agent_id="a", task_definition_id="t", task_instance_id="i")
        path = self.root / "tagged.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in records))
        self.db.import_file(path)
        self.assertEqual(self.db.list_runs()["runs"][0]["task_instance_id"], "i")
        with self.assertRaisesRegex(ValueError, "recorded"):
            self.db.import_file(path, task_definition_id="other")
        for values in [{"agent_id": ""}, {"project_id": 12}, {"task_instance_id": "i"}]:
            with self.assertRaises(ValueError):
                validate_identity(values)

    def test_open_trace_and_changed_history_do_not_replace_data(self):
        records = read_records(FIXTURES / "success.jsonl")
        path = self.root / "open.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in records if r["event"] != "trace_end"))
        with self.assertRaisesRegex(ValueError, "still open"):
            self.db.import_file(path)
        self.assertEqual(self.db.list_runs()["runs"], [])
        self.db.import_file(FIXTURES / "success.jsonl")
        records[0]["data"]["extra"] = "changed"
        path.write_text("\n".join(json.dumps(r) for r in records))
        with self.assertRaisesRegex(ValueError, "refusing to replace"):
            self.db.import_file(path)
        self.assertEqual(len(self.db.list_runs()["runs"]), 1)

    def test_missing_and_future_database_fail_safely(self):
        missing = self.root / "missing.sqlite3"
        with self.assertRaises(sqlite3.OperationalError):
            SQLiteRunStore(missing).check()
        self.assertFalse(missing.exists())
        other = self.root / "other.sqlite3"
        with sqlite3.connect(other) as c:
            c.execute("PRAGMA user_version=999")
        with self.assertRaises(ValueError):
            SQLiteRunStore(other).initialize()
        with self.assertRaises(ValueError):
            SQLiteRunStore(other).check()

    def test_http_roundtrip_through_sqlite(self):
        self.db.import_file(FIXTURES / "content-success.jsonl", provider="openai")
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.db))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with urllib.request.urlopen(base + "/api/runs") as response:
                runs = json.load(response)["runs"]
            self.assertEqual(len(runs), 1)
            with urllib.request.urlopen(base + "/api/runs/" + runs[0]["id"]) as response:
                self.assertNotIn("gen_ai.input.messages", json.dumps(json.load(response)))
            with urllib.request.urlopen(
                base + "/api/runs/" + runs[0]["id"] + "?content=1"
            ) as response:
                self.assertIn("gen_ai.input.messages", json.dumps(json.load(response)))
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_renamed_source_does_not_create_a_second_run(self):
        source = FIXTURES / "success.jsonl"
        self.db.import_file(source)
        path = self.root / "renamed.jsonl"
        path.write_bytes(source.read_bytes())
        self.db.import_file(path)
        self.assertEqual(len(self.db.list_runs()["runs"]), 1)


if __name__ == "__main__":
    unittest.main()
