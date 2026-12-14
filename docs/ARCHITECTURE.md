# Architecture and design decisions

Agent300 separates recorded execution history from analysis of that history.
The shared contract is `agent300.normalized.v1`; framework-specific exports do
not flow directly into the UI or rule engine.

## Boundaries

| Layer | Responsibility | Main modules |
| --- | --- | --- |
| Capture | Export SDK events, opt-in content and redaction | `telemetry`, `experiment` |
| Normalize | Map IDs, timestamps, model/tool messages and coverage into a versioned document | `normalize_trace`, `model_messages`, `identity` |
| Store | Import closed captures idempotently and retrieve public/content projections | `run_store`, `database` |
| Analyze | Produce evidence-linked findings without changing the trace | `analysis`, `review`, `comparison` |
| Evaluate | Explicit model judgment followed by deterministic validation and saved provenance | `groundedness` |
| Inspect | Serve local API/static assets and link selections to recorded spans | `viewer`, `web/` |

`RunStore` exposes `list_runs` and `get_run`. File and SQLite implementations let
analysis and presentation avoid knowledge of file discovery or SQL. SQLite keeps
normalized documents plus searchable summaries. This is deliberately simple;
it is not yet a span-level analytics warehouse.

Raw captures remain the source of record. Import checks trace closure, source
hashes and identity conflicts rather than silently replacing captured history.
IDs in normalized spans are deterministic, while original identities and source
record references remain available for investigation.

## Facts and interpretations

A span error, captured argument or token count is a recorded observation. Repeated
calls are grouped by tool name, JSON-equivalent arguments and agent invocation.
Labels such as possible retry or potential redundancy are rule interpretations,
not proof of intent. Exact tool policies can describe expected polling/repetition.

Grounding is separate: the final answer must be linked to a captured model request
and its tool evidence. The model proposes claims, verdicts and citations; code
validates the structure, exact source quotations and answer anchors. A narrowly
scoped formatting repair restores Markdown bold markers only when the answer
match is unique. It does not rewrite evidence or establish entailment.

Reports record evaluator configuration and input/prompt fingerprints. A stale or
failed report is not a passing score. The viewer reads saved reports and cannot
trigger paid evaluations.

Comparisons use an arithmetic mean of matching completed recorded executions,
including the selected run and runs before/after it. Exact captured workload
matching intentionally favors a small honest cohort over a broad guessed one.
Synthetic captures and missing metrics do not contribute to the mean. A difference
is not a statistical anomaly verdict.

## Tradeoffs

- **Local files and SQLite:** straightforward replay and debugging, with no service
  dependencies. On-demand scanning is appropriate for a small dataset, not scale.
- **Plain browser assets and stdlib HTTP:** no build requirement or hosted stack.
  The server is localhost-only, unauthenticated and not production hosting.
- **Content opt-in:** metadata can be retained without exposing full payloads.
  Missing content limits analysis and cannot be reconstructed later.
- **Pinned convention mapping:** data semantics do not silently change with an
  upstream documentation update. This is OTel-inspired data, not OTLP transport.
- **Small integration helper:** both example agents reuse capture plumbing, but
  the helper still relies on process-wide OpenAI Agents SDK tracing configuration.
  It is an internal sequential-run boundary, not a concurrency-safe public SDK.

The package is currently intended to run from an editable source checkout. Default
fixture, configuration and artifact paths resolve relative to that checkout.
A future distributed SDK should separate application configuration and resource
locations from the source tree before committing to stable public interfaces.

## Extending it

A new agent within the supported SDK supplies tools and identity to the shared
capture helper. A different framework needs an adapter into the normalized
contract, with fixtures checking IDs, hierarchy, status, timing and content gaps.
Downstream storage, rules and UI should not need that framework's export types.

New analysis rules should return evidence references and limitations and be tested
against known positive/negative cases. New evaluators should preserve provider,
model and input provenance rather than presenting an opaque combined quality score.
Keep capture, normalized history, derived findings and display policy distinct.
