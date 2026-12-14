"""Small, explicitly synthetic smoke benchmark. Use --live to make paid requests."""

import argparse
import json
import os

from dotenv import load_dotenv

from agent300.groundedness import ROOT, EvaluationStore, OpenAIJudge, evaluate_run, fingerprint
from agent300.normalize_trace import normalize_file


def case_document(case):
    document = normalize_file(ROOT / "tests/fixtures/content-success.jsonl", include_content=True)
    document["run"]["trace_id"] = fingerprint({"synthetic_groundedness_case": case["id"]})[:32]
    document["source"]["sha256"] = fingerprint(case)
    document["run"]["name"] = "Synthetic groundedness test: " + case["id"]
    document["run"]["content"]["final_output"] = case["answer"]
    for span in document["spans"]:
        attrs = span["attributes"]
        output = attrs.get("gen_ai.output.messages", [])
        if any(p.get("type") == "text" for m in output for p in m.get("parts", [])):
            attrs["gen_ai.output.messages"] = [
                {"role": "assistant", "parts": [{"type": "text", "content": case["answer"]}]}
            ]
            attrs["gen_ai.input.messages"] = [
                {
                    "role": "tool",
                    "parts": [
                        {
                            "type": "tool_call_response",
                            "id": "synthetic-tool-call",
                            "response": case["source"],
                        }
                    ],
                }
            ]
    return document


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--model")
    parser.add_argument(
        "--case", action="append", help="Evaluate only named case IDs; repeat for multiple cases"
    )
    args = parser.parse_args()
    cases = json.loads((ROOT / "examples/groundedness_cases.json").read_text())
    if args.case:
        unknown = set(args.case) - {case["id"] for case in cases}
        if unknown:
            parser.error("Unknown case IDs: " + ", ".join(sorted(unknown)))
        cases = [case for case in cases if case["id"] in args.case]
    if not args.live:
        print(
            f"{len(cases)} synthetic cases available. Add --live to make paid evaluation requests."
        )
        return 0
    load_dotenv(ROOT / ".env")
    model = args.model or os.getenv("GROUNDEDNESS_MODEL") or os.getenv("OPENAI_MODEL")
    if not model:
        parser.error("Set --model or OPENAI_MODEL")
    store = EvaluationStore(ROOT / "data/groundedness-benchmark")
    passed = 0
    tokens = 0
    results = []
    for case in cases:
        report = evaluate_run(case_document(case), OpenAIJudge(model), model=model)
        store.save(report)
        actual = report["summary"] or {}
        ok = report["status"] == "completed" and all(
            actual.get(k) == v for k, v in case["expected"].items()
        )
        passed += ok
        tokens += (report["evaluator"].get("usage") or {}).get("total_tokens", 0)
        results.append(
            {
                "case": case["id"],
                "pass": ok,
                "status": report["status"],
                "summary": report["summary"],
                "reason": report["reason"],
            }
        )
        print(json.dumps(results[-1]), flush=True)
    result = {
        "model": model,
        "passed": passed,
        "total": len(cases),
        "total_tokens": tokens,
        "results": results,
    }
    (ROOT / "data/groundedness-benchmark/results.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    print(
        f"{passed}/{len(cases)} cases passed; {tokens} evaluator tokens. This is a smoke test, not an accuracy estimate."
    )
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
