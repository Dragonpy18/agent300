# Groundedness: claims and captured evidence

Groundedness is an optional, paid LLM evaluation of whether the final answer is
faithful to the tool evidence captured in the model request that produced it.
It is separate from execution status, deterministic repetition findings, source
credibility, and real-world fact checking. The evaluator has no browsing/tools.
Opening or refreshing the viewer never invokes the evaluator.

## Run it

From the repository root with the virtual environment active:

```bash
python -m agent300.groundedness examples/fixtures/poc-news-recorded.jsonl
# Or use the SQLite run ID from /api/runs:
python -m agent300.groundedness --db data/agent300.sqlite3 --run-id TRACE_ID
```

The model is chosen explicitly with `--model`, otherwise `GROUNDEDNESS_MODEL`,
otherwise the existing `OPENAI_MODEL` in `.env`. The trace's original agent model
is not silently changed. API credentials remain in `.env`. Source text and the
answer are sent to the configured OpenAI model when you run this command.

Completed reports are reused for the same trace/source hash, evaluation input,
prompt, implementation version, and requested model. `--force` requests a fresh
call. No automatic SDK retries are enabled. Requests have a 90-second timeout,
7,000 output-token cap, and a 60,000-character input cap. Oversized input is
rejected rather than silently truncated. `store=False` is passed to Responses;
this does not claim to override the provider's account-level retention policies.

Reports are versioned JSON files under ignored `data/groundedness/`, created with
owner-only file permissions. They contain sensitive claim/source excerpts.
`--evaluations DIRECTORY` overrides the location in both the evaluator and viewer.
Raw traces, normalized documents, and the SQLite run schema remain unchanged.
The normalized `evaluations` array is still empty; reports are separate artifacts.

Restart the viewer after updating its code, then refresh it:

```bash
python -m agent300.viewer --db data/agent300.sqlite3 --analysis-policies examples/tool_policies.json
```

The Groundedness panel shows saved counts and evaluator provenance. Enable
**Show recorded content** to see individual claims, explanations, source quotations,
and links to the model span whose captured input contains that evidence.
Repetition review badges continue to represent deterministic behavioral analysis;
groundedness is not silently folded into those badges.

## Exact processing flow

```mermaid
flowchart TD
    A[Agent execution] --> B[Capture spans and optional content]
    B --> C[Normalize and save run]
    C --> D[Behavioral rules: errors, same tool and equivalent arguments]
    D --> E[Compare results, timing and configured repeat policies]
    E --> F[Templated findings and review badges: no LLM call]
    C --> G[Explicit groundedness CLI request]
    G --> H[Rules: completed run, unique answer model span, captured tool evidence]
    H --> I[Reuse matching saved result or call evaluator LLM]
    I --> J[LLM extracts claims, assigns verdicts and cites passages]
    J --> K[Rules validate structure, answer excerpts, source IDs and exact quotations]
    K --> L[Code counts verdicts and saves a separate evaluation]
    L --> M[Viewer reads saved result without another LLM call]
```

Behavioral analysis in `analysis.py` groups equivalent calls within the nearest
agent invocation. Three no-error matching calls with identical results can flag
potential redundancy. Repeated errors flag failures; failure followed by a
matching call can suggest a retry. Polling/repetition policies change the category.
These are review signals, not proof of accidental behavior. No cross-run anomaly
baseline is implemented, and groundedness does not reinterpret these findings.

Groundedness preparation requires a completed, closed run, captured non-redacted
text final answer, and exactly one matching complete model response with no span
error. The final response's captured input must have tool responses and no omitted input
items. New captures distinguish input/output omissions; omitted output reasoning
does not remove tool evidence. Legacy combined omissions remain conservative. Evidence is those input tool responses, not all tool spans in the trace,
later results, the user prompt, or the final answer itself. Source provenance
includes model span ID, message/part index, and tool call ID where captured.

A captured tool response is evidence the model received; it is not proof that the
tool succeeded or the source was correct. Failed-tool/error text can be present
in the model conversation. The evaluator should not infer facts absent from it.
This first adapter intentionally declines ambiguous/missing captures instead of
pooling evidence across agents. Other framework/content adapters can be added.

The evaluator LLM extracts atomic factual claims, preserving exact answer excerpts,
and labels them:

- `supported`: the cited evidence entails the claim.
- `contradicted`: the evidence explicitly conflicts with the claim.
- `insufficient_evidence`: neither support nor contradiction is established.

It treats source/answer instructions as untrusted data. Code validates the typed
response, nonempty claim text, duplicate claim text, exact answer excerpts, known
source IDs, and exact contiguous quotations. Supported/contradicted claims must
have citations. An answer excerpt differing only in Markdown bold markers may be mapped to a
unique exact raw answer substring, recording the original excerpt and repair note.
No source-quotation normalization is performed. Any other invalid anchor rejects
the whole evaluation; invalid claims
are not silently discarded from the denominator. This validates anchors, **not
semantic entailment, atomicity, or completeness of claim extraction**.

Code computes the counts and `supported_fraction = supported / total_claims`.
The fraction is not model confidence or a probability that the answer is true.
Claims are equally weighted; a critical falsehood can be hidden by many minor
supported claims. Claim segmentation can vary, so compare the claim evidence,
not just the fraction. The viewer leads with counts, not a percentage.

Missing/omitted/redacted/oversized input yields `unable_to_assess`; API refusal,
request failure, incomplete output, or invalid citations yield `evaluator_error`.
Neither gets a zero score. No factual claims yields `no_factual_claims` and a null
fraction. An empty claim list could also reflect evaluator failure to extract;
it must not be presented as a perfect score.

## Saved report

```json
{
  "schema_version": "agent300.groundedness.v1",
  "evaluation_id": "unique generated ID",
  "trace_id": "normalized trace ID",
  "source_sha256": "raw capture hash",
  "input_sha256": "answer and evidence hash",
  "prompt_version": "claims-tool-evidence.v1",
  "prompt_sha256": "exact evaluator instructions hash",
  "created_at": "UTC timestamp",
  "evaluator": {
    "provider": "openai",
    "requested_model": "configured model",
    "returned_model": "actual response model",
    "response_id": "provider response ID",
    "usage": {"input_tokens": 123, "output_tokens": 45, "total_tokens": 168}
  },
  "status": "completed",
  "reason": null,
  "summary": {
    "total_claims": 3, "supported": 1, "contradicted": 1,
    "insufficient_evidence": 1, "supported_fraction": 0.3333333333333333
  },
  "claims": [{
    "id": "c1", "answer_excerpt": "exact answer text", "claim": "atomic factual claim",
    "verdict": "supported", "explanation": "short evidence-based justification",
    "citations": [{"source_id": "e1", "quote": "exact captured source passage"}]
  }],
  "sources": [{
    "source_id": "e1", "text": "captured tool response",
    "model_span_id": "span ID", "message_index": 2, "part_index": 0,
    "tool_call_id": "captured call ID or null"
  }]
}
```

Example is abbreviated: a real three-claim report contains three claims.
`schemas/groundedness_judgment.schema.json` describes the model's response contract;
saved reports add IDs, provenance, sources, status, and calculated summaries.

`GET /api/runs/ID/groundedness` reads the latest report matching current source,
evaluation input and evaluator prompt. It exposes metadata/counts only.
`?content=1` additionally returns claims and sources. No match returns
`{"status":"not_evaluated"}`. Reports from another prompt/capture are not reused.
All API access is local/read-only; there is no HTTP endpoint that triggers payment.

## Validation and future work

```bash
python -m unittest discover -s tests
node --test tests/test_navigation.cjs
python -m examples.groundedness_check       # List cases; no paid requests
python -m examples.groundedness_check --live # Explicit paid requests
```

Controlled cases and expected counts are in `examples/groundedness_cases.json`.
These are explicitly synthetic and use a fixture-based normalized adapter;
benchmark artifacts live separately in `data/groundedness-benchmark/`.
Cases cover support, contradiction, absent facts, mixed verdicts and a source
instruction trying to manipulate the judge. The test is a smoke check, not an
accuracy/calibration measurement or a guarantee against prompt injection.

The `judge(payload) -> (judgment, metadata)` boundary allows alternative judges
without changing capture or storage. Better labeled examples, evaluator
disagreement, importance weighting and adapters for multi-agent/nontext outputs
remain future work. The small controlled set is a smoke check, not a calibration
or accuracy benchmark.

## Related documentation

See [architecture](ARCHITECTURE.md) for evaluation boundaries,
[integration](INTEGRATION.md) for capturing your own agent, and the
[README](../README.md) for the offline demo. The public demo does not bundle paid
evaluation results. Local evaluator reports remain under ignored data/.
