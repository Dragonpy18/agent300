import json
import tempfile
import unittest
from pathlib import Path

from agent300.inspect_trace import inspect_run


class InspectorTests(unittest.TestCase):
    def inspect(self, records):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "run.jsonl"
            path.write_text("\n".join(json.dumps(r) for r in records))
            return inspect_run(path)

    def test_parent_usage_is_not_counted_again(self):
        def span(id, parent, kind, usage):
            return {
                "event": "span_end",
                "data": {
                    "id": id,
                    "parent_id": parent,
                    "span_data": {"type": kind, "usage": usage},
                    "error": None,
                },
            }

        usage = {"input_tokens": 12, "output_tokens": 3}
        output = self.inspect(
            [span("parent", None, "custom", usage), span("child", "parent", "response", usage)]
        )
        self.assertIn("input=12, output=3, total=15", output)
        self.assertIn("unknown; no run_end", output)

    def test_failure_metadata_and_unfinished_span_remain_visible(self):
        output = self.inspect(
            [
                {
                    "event": "run_end",
                    "data": {
                        "status": "failed",
                        "error": {"message": "boom"},
                        "final_output": None,
                    },
                },
                {
                    "event": "span_start",
                    "data": {
                        "id": "tool",
                        "parent_id": None,
                        "span_data": {"type": "function", "name": "broken"},
                        "error": None,
                    },
                },
            ]
        )
        self.assertIn("Status: failed", output)
        self.assertIn("unfinished", output)
        self.assertIn("boom", output)
        self.assertIn("Trace closed: False", output)


if __name__ == "__main__":
    unittest.main()
