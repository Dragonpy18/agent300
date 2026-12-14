import copy
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.request import urlopen

from agent300.groundedness import (
    EvaluationStore,
    Judgment,
    OpenAIJudge,
    evaluate_run,
    prepare_input,
    public_report,
    validate_judgment,
)
from agent300.normalize_trace import normalize_file
from agent300.run_store import FileRunStore
from agent300.viewer import make_handler

FIXTURE = Path(__file__).parent / "fixtures" / "content-success.jsonl"


def document():
    return normalize_file(FIXTURE, include_content=True)


def judgment(payload, verdict="supported"):
    return {
        "claims": [
            {
                "answer_excerpt": payload["answer"].splitlines()[-1],
                "claim": "The fictional team released evaluation tasks.",
                "verdict": verdict,
                "explanation": "The captured source describes released tasks.",
                "citations": [
                    {
                        "source_id": "e1",
                        "quote": "A fictional research team released tasks that measure tool-use reliability.",
                    }
                ],
            }
        ]
    }


class GroundednessTests(unittest.TestCase):
    def test_input_is_exact_answer_model_tool_context_only(self):
        doc = document()
        doc["spans"].append(
            {
                "span_id": "unrelated",
                "attributes": {
                    "gen_ai.operation.name": "execute_tool",
                    "gen_ai.tool.call.result": "DO NOT USE",
                },
            }
        )
        payload = prepare_input(doc)
        self.assertEqual(len(payload["sources"]), 1)
        self.assertNotIn("DO NOT USE", json.dumps(payload))
        self.assertIn("tool_call_id", payload["sources"][0])

    def test_citations_and_claim_excerpts_are_validated(self):
        payload = prepare_input(document())
        for mutate in (
            lambda j: j["claims"][0].update(answer_excerpt="invented excerpt"),
            lambda j: j["claims"][0]["citations"][0].update(source_id="e99"),
            lambda j: j["claims"][0]["citations"][0].update(quote="invented quote"),
            lambda j: j["claims"][0].update(citations=[]),
            lambda j: j["claims"].append(copy.deepcopy(j["claims"][0])),
        ):
            j = judgment(payload)
            mutate(j)
            with self.assertRaises(ValueError):
                validate_judgment(payload, j)

    def test_unique_bold_formatting_repairs_answer_only(self):
        payload = {
            "answer": "Notice A says **09:00**.",
            "sources": [{"source_id": "e1", "text": "Opens at 09:00."}],
        }
        j = {
            "claims": [
                {
                    "answer_excerpt": "Notice A says 09:00",
                    "claim": "Notice A states 09:00.",
                    "verdict": "supported",
                    "explanation": "The time is stated.",
                    "citations": [{"source_id": "e1", "quote": "Opens at 09:00."}],
                }
            ]
        }
        claims, _ = validate_judgment(payload, j)
        self.assertIn(claims[0]["answer_excerpt"], payload["answer"])
        self.assertEqual(claims[0]["original_answer_excerpt"], "Notice A says 09:00")
        self.assertEqual(claims[0]["citations"], j["claims"][0]["citations"])
        payload["answer"] = "Notice A says **09:00**. Notice A says **09:00**."
        with self.assertRaises(ValueError):
            validate_judgment(payload, j)
        payload["answer"] = "Notice A says **10:00**."
        with self.assertRaises(ValueError):
            validate_judgment(payload, j)
        payload["answer"] = "Notice A says **09:00**."
        j["claims"][0]["citations"][0]["quote"] = "Opens at **09:00**."
        with self.assertRaises(ValueError):
            validate_judgment(payload, j)

    def test_counts_are_calculated_in_code_no_confidence_score(self):
        payload = prepare_input(document())
        j = judgment(payload)
        for verdict in ("contradicted", "insufficient_evidence"):
            c = copy.deepcopy(j["claims"][0])
            c.update(claim=verdict, verdict=verdict)
            j["claims"].append(c)
        claims, summary = validate_judgment(payload, j)
        self.assertEqual(
            summary,
            {
                "total_claims": 3,
                "supported": 1,
                "contradicted": 1,
                "insufficient_evidence": 1,
                "supported_fraction": 1 / 3,
            },
        )
        self.assertEqual(claims[2]["id"], "c3")

    def test_missing_redacted_ambiguous_and_partial_capture_never_call_model(self):
        for change in ("content", "sources", "closed", "redacted", "omitted", "ambiguous"):
            doc = document()
            final = next(
                s
                for s in doc["spans"]
                if s["attributes"]
                .get("gen_ai.output.messages", [{}])[0]
                .get("parts", [{}])[0]
                .get("type")
                == "text"
            )
            if change == "content":
                doc["run"]["content"] = None
            if change == "sources":
                final["attributes"]["gen_ai.input.messages"] = []
            if change == "closed":
                doc["run"]["trace_closed"] = False
            if change == "redacted":
                doc["run"]["content"]["final_output"] = "[REDACTED]"
            if change == "omitted":
                final["attributes"]["agent300.content.omitted_items"] = 1
            if change == "ambiguous":
                doc["spans"].append(copy.deepcopy(final))

            def fail(payload):
                raise AssertionError("Must not call judge")

            report = evaluate_run(doc, fail, model="test")
            self.assertEqual(report["status"], "unable_to_assess", change)
            self.assertIsNone(report["summary"])

    def test_failures_and_refusal_do_not_become_zero_scores(self):
        for judge in (lambda p: (None, {}), lambda p: ({"claims": [{}]}, {})):
            report = evaluate_run(document(), judge, model="test")
            self.assertEqual(report["status"], "evaluator_error")
            self.assertIsNone(report["summary"])
        report = evaluate_run(document(), lambda p: ({"claims": []}, {}), model="test")
        self.assertEqual(report["status"], "no_factual_claims")
        self.assertIsNone(report["summary"]["supported_fraction"])

    def test_reports_are_separate_cached_and_invalidated(self):
        doc = document()
        original = copy.deepcopy(doc)
        report = evaluate_run(
            doc, lambda p: (judgment(p), {"usage": {"total_tokens": 10}}), model="test"
        )
        self.assertEqual(doc, original)
        with tempfile.TemporaryDirectory() as temp:
            store = EvaluationStore(temp)
            path = store.save(report)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(
                store.latest(doc, model="test")["evaluation_id"], report["evaluation_id"]
            )
            self.assertIsNone(store.latest(doc, model="different"))
            doc["source"]["sha256"] = "changed"
            self.assertIsNone(store.latest(doc))
            doc = copy.deepcopy(original)
            doc["run"]["content"]["final_output"] = "changed"
            self.assertIsNone(store.latest(doc))
        projection = json.dumps(public_report(report))
        self.assertNotIn("released evaluation tasks", projection)
        self.assertNotIn("fictional research team", projection)

    def test_openai_boundary_is_bounded_and_does_not_store_or_use_tools(self):
        response = Mock(status="completed", model="test-returned", id="response", usage=None)
        response.output_parsed = Judgment(claims=[])
        with patch("openai.OpenAI") as client:
            client.return_value.responses.parse.return_value = response
            result, metadata = OpenAIJudge("test")(prepare_input(document()))
            self.assertEqual(result, {"claims": []})
            client.assert_called_once_with(max_retries=0, timeout=90)
            request = client.return_value.responses.parse.call_args.kwargs
            self.assertFalse(request["store"])
            self.assertNotIn("tools", request)
            self.assertEqual(request["max_output_tokens"], 7000)
            self.assertEqual(metadata["returned_model"], "test-returned")

    def test_output_omission_is_not_missing_source_evidence(self):
        doc = document()
        final = next(
            s
            for s in doc["spans"]
            if any(
                p.get("type") == "text"
                for m in s["attributes"].get("gen_ai.output.messages", [])
                for p in m["parts"]
            )
        )
        final["attributes"].update(
            {
                "agent300.content.omitted_items": 1,
                "agent300.content.input_omitted_items": 0,
                "agent300.content.output_omitted_items": 1,
            }
        )
        self.assertTrue(prepare_input(doc)["sources"])
        final["attributes"]["agent300.content.input_omitted_items"] = 1
        with self.assertRaisesRegex(ValueError, "omitted"):
            prepare_input(doc)

    def test_oversized_input_is_not_silently_truncated(self):
        doc = document()
        final = next(
            s
            for s in doc["spans"]
            if any(
                p.get("type") == "text"
                for m in s["attributes"].get("gen_ai.output.messages", [])
                for p in m["parts"]
            )
        )
        final["attributes"]["gen_ai.input.messages"] = [
            {"parts": [{"type": "tool_call_response", "response": "a" * 60001}]}
        ]
        with self.assertRaisesRegex(ValueError, "size limit"):
            prepare_input(doc)

    def test_read_only_http_content_gate(self):
        with tempfile.TemporaryDirectory() as temp:
            store = EvaluationStore(temp)
            files = FileRunStore(FIXTURE.parent)
            run = next(r for r in files.list_runs()["runs"] if r["file_name"] == FIXTURE.name)
            doc = files.get_run(run["id"], include_content=True)
            store.save(evaluate_run(doc, lambda p: (judgment(p), {}), model="test"))
            server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(files, evaluations=store))
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/api/runs/{run['id']}/groundedness"
                with urlopen(url) as response:
                    public = json.load(response)
                self.assertEqual(public["status"], "completed")
                self.assertNotIn("claims", public)
                with urlopen(url + "?content=1") as response:
                    private = json.load(response)
                self.assertEqual(len(private["claims"]), 1)
                self.assertEqual(len(private["sources"]), 1)
            finally:
                server.shutdown()
                server.server_close()
                worker.join()


if __name__ == "__main__":
    unittest.main()
