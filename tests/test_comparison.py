import copy
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

from agent300.comparison import compare_run
from agent300.groundedness import EvaluationStore
from agent300.normalize_trace import normalize_file
from agent300.run_store import summarize_run
from agent300.viewer import make_handler

BASE = Path(__file__).parent / "fixtures/content-success.jsonl"


def doc(i, synthetic=False):
    d = normalize_file(BASE, include_content=True)
    r = d["run"]
    r.update(
        trace_id=str(i),
        project_id="p",
        agent_id="a",
        task_definition_id="t",
        task_instance_id=f"occurrence-{i}",
        start_time_unix_nano=i * 1000000000,
        end_time_unix_nano=(i * 1000000000) + 100000000,
        demo={
            "kind": "synthetic" if synthetic else "live",
            "scenario": "test",
            "based_on_trace_id": None,
        },
    )
    d["source"]["sha256"] = str(i)
    r["content"]["prompt"] = "UNIQUE_PRIVATE_QUESTION"
    return d


class Store:
    def __init__(self, *docs):
        self.docs = {d["run"]["trace_id"]: d for d in docs}

    def get_run(self, id, *, include_content=False):
        return copy.deepcopy(self.docs[id])

    def list_runs(self):
        return {"runs": [summarize_run(d, id, id) for id, d in self.docs.items()], "issues": []}


class ComparisonTests(unittest.TestCase):
    def test_mean_includes_selected_and_later_runs_but_excludes_synthetic_and_failures(self):
        a, b, selected = doc(1), doc(2), doc(5)
        b["run"]["end_time_unix_nano"] += 100000000
        future = doc(6)
        fake = doc(3, True)
        failed = doc(4)
        failed["run"]["status"] = "failed"
        store = Store(a, b, selected, future, fake, failed)
        report = compare_run(store, "5")
        self.assertEqual(set(compare_run(store, "1")["baseline_run_ids"]), {"1", "2", "5", "6"})
        self.assertEqual(report["baseline_count"], 4)
        self.assertEqual(set(report["baseline_run_ids"]), {"1", "2", "5", "6"})
        duration = next(m for m in report["metrics"] if m["key"] == "duration_ms")
        self.assertEqual(duration["baseline_mean"], 125)
        self.assertEqual(duration["selected"], 100)
        self.assertEqual(duration["delta"], -25)
        self.assertEqual(report["excluded"]["synthetic"], 1)

    def test_question_instructions_model_task_and_evidence_must_match(self):
        for field in ("question", "instructions", "model", "task", "evidence"):
            selected = doc(5)
            other = doc(1)
            if field == "question":
                other["run"]["content"]["prompt"] = "another question"
            elif field == "instructions":
                other["run"]["content"]["instructions"] = "another policy"
            elif field == "model":
                other["run"]["configured_model"] = "another model"
            elif field == "task":
                other["run"]["task_definition_id"] = "another task"
            else:
                s = next(
                    s
                    for s in other["spans"]
                    if s["attributes"].get("gen_ai.operation.name") == "execute_tool"
                )
                s["attributes"]["gen_ai.tool.call.result"] = "changed source evidence"
            self.assertEqual(compare_run(Store(selected, other), "5")["baseline_count"], 1, field)

    def test_missing_capture_or_identity_does_not_infer_workload(self):
        for mutation in ("identity", "content"):
            selected = doc(5)
            if mutation == "identity":
                selected["run"]["agent_id"] = None
            else:
                selected["run"]["content"] = None
            r = compare_run(Store(doc(1), selected), "5")
            self.assertEqual(r["status"], "no_baseline")
            self.assertEqual(r["baseline_count"], 0)

    def test_partial_usage_has_per_metric_samples_not_fake_zero(self):
        a, b = doc(1), doc(2)
        b["run"]["usage"]["complete"] = False
        r = compare_run(Store(a, b, doc(5)), "5")
        metrics = {m["key"]: m for m in r["metrics"]}
        self.assertEqual(metrics["tokens"]["sample_count"], 2)
        self.assertEqual(metrics["tool_calls"]["sample_count"], 3)
        self.assertIsNone(metrics["call_errors"]["relative_percent"])
        self.assertEqual(metrics["call_errors"]["delta"], 0)

    def test_synthetic_selection_can_inspect_real_reference_without_timing(self):
        r = compare_run(Store(doc(1), doc(5, True)), "5")
        self.assertEqual(r["baseline_count"], 1)
        self.assertTrue(r["selected_synthetic"])
        self.assertIsNone(next(m for m in r["metrics"] if m["key"] == "duration_ms")["selected"])

    def test_duplicate_capture_is_not_an_extra_sample(self):
        a, b = doc(1), doc(2)
        b["source"]["sha256"] = a["source"]["sha256"]
        r = compare_run(Store(a, b, doc(5)), "5")
        self.assertEqual(r["baseline_count"], 2)

    def test_http_response_never_exposes_prompt_evidence_or_claim_text(self):
        with tempfile.TemporaryDirectory() as temp:
            server = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                make_handler(Store(doc(1), doc(5)), evaluations=EvaluationStore(temp)),
            )
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with urlopen(
                    f"http://127.0.0.1:{server.server_port}/api/runs/5/comparison"
                ) as response:
                    body = response.read().decode()
                    r = json.loads(body)
                self.assertEqual(r["status"], "available")
                self.assertNotIn("UNIQUE_PRIVATE_QUESTION", body)
                self.assertNotIn("fictional research team", body)
                self.assertNotIn("claims", r)
            finally:
                server.shutdown()
                server.server_close()
                worker.join()


if __name__ == "__main__":
    unittest.main()
