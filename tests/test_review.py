import json
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

from agent300.normalize_trace import normalize_records
from agent300.review import review_summary
from agent300.run_store import FileRunStore
from agent300.viewer import make_handler
from examples.analysis_scenarios import build_scenario


class ReviewTests(unittest.TestCase):
    def test_review_and_execution_are_independent(self):
        run = normalize_records(build_scenario("redundant"), include_content=True)
        summary = review_summary(run)
        self.assertEqual(run["run"]["status"], "completed")
        self.assertTrue(summary["needs_review"])
        self.assertEqual(summary["warning_count"], 1)
        self.assertEqual(summary["failed_call_count"], 0)
        retry = review_summary(normalize_records(build_scenario("retry"), include_content=True))
        self.assertTrue(retry["needs_review"])
        self.assertEqual(retry["warning_count"], 0)
        self.assertEqual(retry["observation_count"], 1)
        self.assertEqual(retry["failed_call_count"], 1)

    def test_policy_observation_is_not_a_warning(self):
        run = normalize_records(build_scenario("polling"), include_content=True)
        summary = review_summary(
            run, policies={"tools": {"check_job_status": {"repeat_behavior": "polling"}}}
        )
        self.assertEqual(summary["state"], "observations")
        self.assertFalse(summary["needs_review"])

    def test_actual_missing_arguments_still_insufficient(self):
        run = normalize_records(build_scenario("redundant"))
        self.assertEqual(review_summary(run)["state"], "insufficient")

    def test_review_list_and_analysis_do_not_return_hidden_content(self):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder) / "synthetic.jsonl"
            records = build_scenario("redundant")
            for record in records:
                data = record["data"]
                if (
                    record["event"] == "span_end"
                    and data.get("span_data", {}).get("type") == "function"
                ):
                    data["span_data"]["input"] = json.dumps({"private": "UNIQUE_PRIVATE_ARGUMENT"})
                    data["span_data"]["output"] = "UNIQUE_PRIVATE_RESULT"
            p.write_text("".join(json.dumps(r) + "\n" for r in records))
            store = FileRunStore(Path(folder))
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with urllib.request.urlopen(base + "/api/runs?review=1") as response:
                    text = response.read().decode()
                    listing = json.loads(text)
                self.assertNotIn("UNIQUE_PRIVATE", text)
                self.assertTrue(listing["runs"][0]["review"]["needs_review"])
                run_id = listing["runs"][0]["id"]
                with urllib.request.urlopen(base + f"/api/runs/{run_id}") as response:
                    text = response.read().decode()
                self.assertNotIn("UNIQUE_PRIVATE", text)
                self.assertIsNone(json.loads(text)["run"]["content"])
                with urllib.request.urlopen(base + f"/api/runs/{run_id}/analysis") as response:
                    text = response.read().decode()
                    report = json.loads(text)
                self.assertNotIn("UNIQUE_PRIVATE", text)
                self.assertEqual(report["findings"][0]["category"], "potentially_redundant")
                with urllib.request.urlopen(base + "/navigation.js") as response:
                    self.assertEqual(response.status, 200)
            finally:
                server.shutdown()
                server.server_close()
                thread.join()


if __name__ == "__main__":
    unittest.main()
