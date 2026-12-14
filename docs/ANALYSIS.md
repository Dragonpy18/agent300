# Behavioral analysis

`agent300.analysis.analyze_run(document, policies=None)` consumes normalized data
and returns a separate `agent300.analysis.v1` report. It makes no model calls and
does not mutate the captured history or normalized evaluations array.

## Evidence and scope

Tool calls are matched by normalized tool name and JSON-equivalent arguments
within the nearest captured agent invocation. Missing/redacted arguments are not
assumed to be empty. Original span IDs link findings to the execution inspector.

Recorded facts include call count, span error status, timing and captured result
comparison. Categories are interpretations of those observations:

| Category | Meaning |
| --- | --- |
| `potentially_redundant` | Matching closed calls returned identical captured results without recorded span errors. |
| `repeated_failures` | At least two matching calls recorded errors. |
| `possible_retry` | A matching call followed a recorded failure. Intent and application recovery remain unestablished. |
| `expected_polling` / `expected_repeat` | Repetition matches an explicit tool policy. |
| `concurrent_repeat` | Matching calls overlap. |
| `changing_results` | Matching calls returned different captured results. |
| `repeated_calls` | Repetition exists but evidence does not support a stronger category. |

Recorded tool/model errors are counted separately from propagated agent-wrapper
errors. A later matching call without an error is a recovery candidate, not proof
that the application achieved its goal. Error-like text in a tool result is not
silently converted into a span error.

Reports include capture coverage and limitations. Missing scope, timing or payloads
can restrict the conclusion. Summed tool time is not elapsed run time, particularly
for overlapping calls. Rules do not measure correctness, groundedness or intent.
They do not create cross-run statistical anomaly verdicts.

## Expected repetition policies

Policies are exact-tool-name declarations supplied to the analyzer or viewer:

```json
{
  "tools": {
    "check_job_status": {"repeat_behavior": "polling"},
    "verify_inventory": {"repeat_behavior": "repeat_expected"}
  }
}
```

Supported behaviors: `unspecified`, `polling`, `repeat_expected`, `retry_expected`.
Policies are configuration, not inferred intent; errors still remain recorded.
Use `--analysis-policies examples/tool_policies.json` with the viewer to load one.

## Run offline

```sh
python -m agent300.analysis examples/fixtures/poc-news-recorded.jsonl --include-content
```

The viewer analyzes saved content without returning raw payloads in findings.
Showing recorded text is a separate opt-in. Its metadata-only analysis option
intentionally has lower coverage. See [VIEWER.md](VIEWER.md) for the endpoint.
The report contract is [analysis.schema.json](../schemas/analysis.schema.json).

Deterministic synthetic examples in `examples/analysis_scenarios.py` cover
redundancy, retries, polling and repeated failures without making model requests.
They are constructed test fixtures, not measurements of live agent reliability.
Grounding is a separate explicit evaluation; see [GROUNDEDNESS.md](GROUNDEDNESS.md).
