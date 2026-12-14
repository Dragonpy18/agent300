import json
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from agent300.experiment import run_captured_agent
from examples.document_agent import CASES, retrieve_passages


class DocumentTests(unittest.TestCase):
    def test_retrieval_cites_exact_known_passages(self):
        result = retrieve_passages("borrow books loan", ["cedar-borrowing"])
        self.assertEqual(len(result["passages"]), 1)
        self.assertEqual(result["passages"][0]["document_id"], "cedar-borrowing")
        self.assertIn("three books", result["passages"][0]["passage"])
        self.assertIn("fourteen days", result["passages"][0]["passage"])

    def test_missing_count_is_not_invented(self):
        result = retrieve_passages("employees Cedar Library", CASES["missing"]["documents"])
        self.assertEqual(len(result["passages"]), 1)
        self.assertNotIn("employees", result["passages"][0]["passage"])
        self.assertIn("does not describe staffing", result["passages"][0]["passage"])

    def test_conflicting_sources_are_both_returned(self):
        result = retrieve_passages("Monday opening time", CASES["conflicting"]["documents"])
        self.assertEqual(
            {p["document_id"] for p in result["passages"]}, {"cedar-hours-a", "cedar-hours-b"}
        )
        self.assertIn("09:00", result["passages"][0]["passage"])
        self.assertIn("10:00", result["passages"][1]["passage"])

    def test_retrieval_scope_is_bounded(self):
        with self.assertRaises(ValueError):
            retrieve_passages("anything", ["../../.env"])
        self.assertEqual(retrieve_passages("unrelated zebra", ["cedar-borrowing"])["passages"], [])


class HarnessTests(unittest.IsolatedAsyncioTestCase):
    async def test_shared_harness_captures_success_and_failure(self):
        for failed in (False, True):
            with tempfile.TemporaryDirectory() as directory:
                runner = (
                    AsyncMock(side_effect=RuntimeError("test error"))
                    if failed
                    else AsyncMock(return_value=SimpleNamespace(final_output="test answer"))
                )
                with (
                    patch("agent300.experiment.ROOT", Path(directory)),
                    patch.dict(
                        "os.environ",
                        {
                            "OPENAI_API_KEY": "test-secret",
                            "OPENAI_MODEL": "test-model",
                            "OPENAI_AGENTS_DISABLE_TRACING": "0",
                        },
                    ),
                    patch("agent300.experiment.Runner.run", runner),
                    patch("agent300.experiment.set_trace_processors"),
                    patch(
                        "agent300.experiment.trace",
                        return_value=nullcontext(SimpleNamespace(trace_id="trace_test")),
                    ),
                ):
                    task = run_captured_agent(
                        name="Test",
                        instructions="test",
                        tools=[],
                        prompt="question",
                        workflow_name="test",
                        scenario="test",
                        capture_content=True,
                    )
                    if failed:
                        with self.assertRaises(RuntimeError):
                            await task
                    else:
                        await task
                path = next((Path(directory) / "traces").glob("*.jsonl"))
                records = [json.loads(line) for line in path.read_text().splitlines()]
                end = next(r["data"] for r in records if r["event"] == "run_end")
                self.assertEqual(end["status"], "failed" if failed else "completed")
                self.assertEqual(end["final_output"], None if failed else "test answer")
                self.assertNotIn("test-secret", path.read_text())


if __name__ == "__main__":
    unittest.main()
