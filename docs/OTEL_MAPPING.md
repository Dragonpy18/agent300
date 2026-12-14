# OpenTelemetry mapping — agent300 normalized v1

For an annotated example and field guide, see [NORMALIZED_DATA.md](NORMALIZED_DATA.md).

Reviewed 2026-11-04. This is an application data contract, **not OTLP JSON or a
claim of full OpenTelemetry conformance**. No collector/exporter is implemented.
The adapter reads OpenAI SDK data; its output has no news-specific fields.
A future framework adapter should produce the same run/span/evaluation envelope.

## Sources and version policy

The old OpenTelemetry GenAI pages now point to a dedicated repository. Its
conventions are Development, so our output records the exact reviewed commit:
`633cbb060b16b1487ea2dcd23c4307edc1a03f01`. Mapping changes require a reviewed
contract change and fixtures; do not silently follow main. This commit is a
source reference, not an official schema URL.

- [Agent operations](https://github.com/open-telemetry/semantic-conventions-genai/blob/633cbb060b16b1487ea2dcd23c4307edc1a03f01/docs/gen-ai/gen-ai-agent-spans.md)
- [Client inference](https://github.com/open-telemetry/semantic-conventions-genai/blob/633cbb060b16b1487ea2dcd23c4307edc1a03f01/docs/gen-ai/client-inference.md)
- [Tool execution and content](https://github.com/open-telemetry/semantic-conventions-genai/blob/633cbb060b16b1487ea2dcd23c4307edc1a03f01/docs/gen-ai/gen-ai-spans.md)
- [OpenAI refinements](https://github.com/open-telemetry/semantic-conventions-genai/blob/633cbb060b16b1487ea2dcd23c4307edc1a03f01/docs/gen-ai/openai.md)
- [Core trace IDs and status](https://opentelemetry.io/docs/specs/otel/trace/api/)

## Contract

`schemas/normalized_trace.schema.json` is the machine-readable application schema.

- `run`: trace identity, configured model, execution outcome, capture closure,
  timestamps, model-only usage totals and optional content/error details.
- `spans`: hierarchy, kinds, names, timestamps, status, semantic attributes,
  source-record references, and capture completeness.
- `evaluations`: separate extension records linked by trace/span IDs, with a
  name, result, optional score and evidence. Reserved in the normalized envelope; saved grounding reports are separate artifacts;
  completing execution never implies a quality pass. Score scales are evaluator-specific.
- `source`, `conventions`, `warnings`: provenance and gaps.

The envelope, JSON field names, completeness flags, evaluation contract and
`agent300.*` attributes are ours. `gen_ai.*`, `openai.*` and `error.type` below
use the reviewed conventions. Events are reserved and empty in v1. Run content
is kept separate; it is not falsely attached to every model call as its input.

## Mapping

| Source | Normalized representation |
|---|---|
| SDK agent span | INTERNAL, `invoke_agent {name}`, `gen_ai.operation.name=invoke_agent`, `gen_ai.agent.name` |
| SDK response/generation span | CLIENT, `chat {model}` when model known, `gen_ai.operation.name=chat` |
| Explicit provider argument | `gen_ai.provider.name`; never inferred solely from SDK identity |
| OpenAI response/generation with provider=openai | `openai.api.type=responses` / `chat_completions` |
| Span model, otherwise single-agent run configuration | `gen_ai.request.model`; fallback labeled `agent300.model.source` |
| Response ID | `gen_ai.response.id` |
| Model usage input/output | `gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens` |
| Cached/cache-written inputs | `gen_ai.usage.cache_read.input_tokens`, `gen_ai.usage.cache_write.input_tokens` |
| Reasoning outputs | `gen_ai.usage.reasoning.output_tokens` (already included in output total) |
| Function span | INTERNAL, `execute_tool {name}`, `gen_ai.operation.name=execute_tool`, `gen_ai.tool.name`, `gen_ai.tool.type=function` |
| Tool input/output, when opted in | `gen_ai.tool.call.arguments` / `gen_ai.tool.call.result` |
| SDK error | ERROR status; `error.type=_OTHER` because exports lack reliable exception classes |
| SDK task/turn/unknown wrappers | INTERNAL with `agent300.framework.operation`; no invented GenAI workflow |

Standalone agent runs are not composable workflows. We retain task/turn wrappers
for lossless structure rather than relabeling SDK internals as `invoke_workflow`.
Multi-agent workflow classification needs additional observed evidence later.
Non-error span status remains UNSET. Run outcome is distinct from span status:
legacy files without `run_end` stay unknown, even when `trace_end` exists.

## IDs, time, usage, and raw data

Core OTel uses nonzero 32-hex trace IDs and 16-hex span IDs. SDK IDs do not fit
that contract. V1 derives IDs from namespaced SHA-256, scoped by source trace for
spans and parents; original IDs remain available. This is offline identity
translation, **not distributed trace-context propagation**. Hash collisions are
theoretical; later ingestion must detect them. A future live SDK should use OTel
ID generation/propagation instead. Source times convert to integer Unix
nanoseconds with exact microsecond arithmetic; absent times remain null.

Only unique model spans contribute usage totals. Parent aggregates and detail
subsets are never added again. Missing usage stays unknown, not zero.
`usage.complete` covers captured model spans, not proof that an interrupted file
contains every call. End snapshots win over starts even if callbacks reorder.
Missing parents retain their reference and emit warnings; cycles/mixed traces fail.

Raw JSONL is unchanged. Normalized records reference zero-based indices of parsed
nonblank records; `source.sha256` fingerprints the source file. `--include-raw`
embeds the original records verbatim and can include all captured content.

## Content and known gaps

Normalized content is omitted by default. `--include-content` includes run text,
tool payloads and error messages. Tool strings are parsed only as JSON; Python
repr remains a string (never evaluated). Failed tools do not receive invented
results. `--include-raw` is a separate explicit opt-in and overrides omission by
embedding the original content. This is omission, not a general-purpose redactor;
operation names and other source identifiers may still contain application data.

For older traces, missing model response snapshots/intermediate messages remain absent.
New opt-in `model_content` records supply per-response messages and returned model names;
see MODEL_CONTENT.md. Finish reasons, tool-span call IDs, server addresses and stable
agent IDs are still not fabricated. A configured model
fallback is limited to single-agent captures; it is not proof of the server's
model snapshot. Required-but-unavailable convention fields remain missing: this
is a partial adapter, not a conformance-certified exporter. Before exporting,
implement resource/scope metadata, OTLP serialization, message schemas and a
content policy, then validate against an actual collector.


## Model content extension (same v1 envelope)

Application `model_content` records join response spans by source trace/span ID.
The normalizer maps their input/output/instructions into `gen_ai.input.messages`,
`gen_ai.output.messages`, and `gen_ai.system_instructions` only with content opt-in.
Returned model metadata populates `gen_ai.response.model`. Model inputs are never
replaced with the run prompt. A Responses output's parts are combined into one
candidate. Source-record indices include the joined content record.
`agent300.content.available` and `agent300.content.omitted_items` expose coverage.
Pinned upstream message schemas are vendored under tests/schemas with attribution.
Capture policy now lives in telemetry.py; default new raw files omit content,
whereas historical raw fixtures retain their original content. Normalization
never modifies either type of source file.
