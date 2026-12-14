import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from agent300.run_store import FileRunStore
from agent300.viewer import browser_json, make_handler

FIXTURES = Path(__file__).parent / "fixtures"


class StoreTests(unittest.TestCase):
    def test_listing_content_opt_in_and_invalid_file_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "success.jsonl").write_bytes((FIXTURES / "content-success.jsonl").read_bytes())
            (root / "failure.jsonl").write_bytes((FIXTURES / "failure.jsonl").read_bytes())
            (root / "bad.jsonl").write_text("{partial")
            (root / "duplicate.normalized.json").write_text("{}")
            store = FileRunStore(root, provider="openai")
            listing = store.list_runs()
            self.assertEqual(len(listing["runs"]), 2)
            self.assertEqual(len(listing["issues"]), 1)
            success = next(r for r in listing["runs"] if r["status"] == "completed")
            self.assertTrue(success["content_available"])
            self.assertEqual(success["usage"]["input_tokens"], 291)
            default = store.get_run(success["id"])
            self.assertIsNone(default["run"]["content"])
            self.assertNotIn("gen_ai.input.messages", json.dumps(default))
            included = store.get_run(success["id"], include_content=True)
            self.assertIn("gen_ai.input.messages", json.dumps(included))
            self.assertIsNone(included["raw_records"])
            with self.assertRaises(KeyError):
                store.get_run("../.env")

    def test_symlinks_and_missing_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "alias.jsonl").symlink_to(FIXTURES / "success.jsonl")
            self.assertEqual(FileRunStore(root).list_runs()["runs"], [])
            with self.assertRaises(ValueError):
                FileRunStore(root / "missing").list_runs()

    def test_timestamp_transport_preserves_precision(self):
        result = browser_json(
            {
                "start_time_unix_nano": 1793820029295598000,
                "tokens": 123,
                "spans": [{"end_time_unix_nano": None}],
            }
        )
        self.assertEqual(result["start_time_unix_nano"], "1793820029295598000")
        self.assertEqual(result["tokens"], 123)
        self.assertIsNone(result["spans"][0]["end_time_unix_nano"])


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # In-memory adapter proves HTTP layer does not rely on filenames/directories.
        class MemoryStore:
            def list_runs(self):
                return {"runs": [{"id": "memory"}], "issues": []}

            def get_run(self, run_id, *, include_content=False):
                if run_id != "memory":
                    raise KeyError(run_id)
                return {
                    "content_requested": include_content,
                    "start_time_unix_nano": 1793820029295598000,
                }

        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(MemoryStore()))
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def test_routes_and_no_arbitrary_file_serving(self):
        for path in ("/", "/app.js", "/style.css"):
            with urllib.request.urlopen(self.base + path) as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
        for path in ("/.env", "/../.env", "/agent.py", "/api/runs/missing"):
            with self.assertRaises(urllib.error.HTTPError) as exc:
                urllib.request.urlopen(self.base + path)
            self.assertEqual(exc.exception.code, 404)

    def test_storage_contract_and_content_query(self):
        with urllib.request.urlopen(self.base + "/api/runs") as response:
            self.assertEqual(json.load(response)["runs"][0]["id"], "memory")
        for query, wanted in [("", False), ("?content=1", True), ("?content=0", False)]:
            with urllib.request.urlopen(self.base + "/api/runs/memory" + query) as response:
                data = json.load(response)
                self.assertEqual(data["content_requested"], wanted)
                self.assertEqual(data["start_time_unix_nano"], "1793820029295598000")


if __name__ == "__main__":
    unittest.main()
