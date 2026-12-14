# Understanding normalized traces

Start here; `OTEL_MAPPING.md` contains the detailed standards mapping and sources.
`schemas/normalized_trace.schema.json` is the machine-readable application contract.

## Why normalize?

Raw trace payloads differ between agent frameworks. Normalization translates
those payloads into one representation analysis and the dashboard can
consume. OpenTelemetry supplies shared concepts and attribute names; agent300
adds provenance and analysis bookkeeping where needed.

There are two separate layers:

1. **Our JSON envelope** (`run`, `spans`, `evaluations`, etc.). This is agent300's
   file format, not a standard OTLP file.
2. **Span attributes** inside that envelope. These reuse standard names when the
   observed data has a matching meaning, plus clearly named custom extensions.

## What the prefixes mean

Dots are literal characters in an attribute's key. For example,
`attributes["gen_ai.request.model"]` accesses one key; this is not a nested
`attributes.gen_ai.request.model` object.

| Prefix/key | Who defines it? | What it tells us | Example |
|---|---|---|---|
| `gen_ai.*` | OpenTelemetry GenAI conventions | Shared AI operation semantics, across providers/frameworks | `gen_ai.request.model`, `gen_ai.usage.input_tokens` |
| `openai.*` | OpenTelemetry's provider-specific OpenAI conventions | Details specific to OpenAI APIs | `openai.api.type = responses` |
| `error.type` | OpenTelemetry general conventions | Error category | `_OTHER` when the captured export lacks the exception type |
| `agent300.*` | This project | Extra provenance/framework information our adapter preserves | `agent300.source.span_id` |

**`agent300.*` does not mean this data only works with our demo agent.** It labels
our extensions so they cannot be mistaken for standard fields. Another adapter
can emit the same `gen_ai.*` fields and add appropriate source metadata.

`openai.api.type` is deliberately provider-specific. Most analysis should depend
on `gen_ai.operation.name` and other shared fields; provider-specific attributes
are useful for deeper inspection, not the required foundation of every adapter.

## A real example

Below is a shortened extract from the saved successful run. It includes just the
first model span and selected top-level fields. It is **not a complete valid
normalized document**: required metadata and the other six spans are omitted.
Consequently, the run totals cover more calls than the one span shown here.

```json
{
  "schema_version": "agent300.normalized.v1",
  "run": {
    "trace_id": "3401913895599f5dae8e4df1e33e202e",
    "status": "completed",
    "configured_model": "gpt-6-luna",
    "usage": {
      "input_tokens": 291,
      "output_tokens": 86,
      "model_spans": 2,
      "model_spans_with_usage": 2,
      "complete": true
    },
    "content": null
  },
  "spans": [
    {
      "trace_id": "3401913895599f5dae8e4df1e33e202e",
      "span_id": "7859e6c23190d9c4",
      "parent_span_id": "c43a6e02a9ef941b",
      "name": "chat gpt-6-luna",
      "kind": "CLIENT",
      "start_time_unix_nano": 1793820029297551000,
      "end_time_unix_nano": 1793820032271463000,
      "status": {
        "code": "UNSET",
        "description": null
      },
      "attributes": {
        "agent300.source.span_id": "span_165fec06db794b769564e62f",
        "agent300.source.span_type": "response",
        "gen_ai.operation.name": "chat",
        "agent300.model.source": "single_agent_run_configuration",
        "gen_ai.request.model": "gpt-6-luna",
        "gen_ai.provider.name": "openai",
        "openai.api.type": "responses",
        "gen_ai.response.id": "resp_02adf81667d660fc006aeb857eeac887d2af62d2780458fe68",
        "gen_ai.usage.input_tokens": 94,
        "gen_ai.usage.output_tokens": 15,
        "gen_ai.usage.cache_read.input_tokens": 0,
        "gen_ai.usage.cache_write.input_tokens": 0,
        "gen_ai.usage.reasoning.output_tokens": 0
      },
      "events": [],
      "source_record_indices": [
        5,
        6
      ],
      "capture_complete": true
    }
  ],
  "evaluations": []
}
```

Read it this way:

- The run completed execution; that does not establish correctness or groundedness.
- Its two model calls used 291 input tokens and 86 output tokens together.
- The shown model span used 94 input tokens and 15 output tokens.
- `chat` describes a model interaction, including one that asks for a tool call;
  it does not mean a human-facing chat screen exists.
- `CLIENT` means the operation calls an external service. Our in-process agent
  and local tool spans use `INTERNAL`.
- `UNSET` means no explicit error status was recorded. It is not a quality rating.
- `agent300.source.span_id` preserves the original SDK ID after ID translation.
- `agent300.source.span_type=response` preserves the SDK's original operation type.
- `agent300.model.source=single_agent_run_configuration` explains where the model
  name came from: our run configuration, not a model snapshot returned by the API.
- `openai.api.type=responses` records the API interface independently of the
  shared operation name `chat`.

## Top-level field guide

| Field | Meaning |
|---|---|
| `schema_version` | Version of our JSON contract; it is not an OpenTelemetry release number. |
| `conventions` | Repository, exact source commit and stability of the GenAI conventions reviewed. |
| `source` | Adapter identity, input record count, original file name and SHA-256 fingerprint. |
| `run` | One overall captured execution and its summary. |
| `spans` | Individual timed operations and their parent relationships. |
| `evaluations` | Reserved quality-check envelope; currently empty. Groundedness reports are separate versioned artifacts linked by trace ID and capture/input hashes. |
| `warnings` | Gaps such as missing metadata or an unobserved parent. Empty does not certify OTel conformance. |
| `raw_records` | Optional original JSONL records, embedded only with `--include-raw`. |

## Run fields

Optional application identity fields now link repeated executions. They are
caller-supplied and null for unclassified historical traces; see [STORAGE.md](STORAGE.md).
`project_id` scopes the application, `agent_id` identifies the agent,
`task_definition_id` groups a recurring job across occurrences, and
`task_instance_id` groups attempts for one occurrence. The trace ID identifies
one run. These are our envelope fields, not newly invented `gen_ai.*` attributes.

| Field | Meaning |
|---|---|
| `trace_id` | Our normalized 32-hex trace identifier, shared by all spans in this run. |
| `source_trace_id` | Original SDK trace identifier. |
| `name` | Source workflow label; a label does not prove the run is a multi-agent workflow. |
| `status` | `completed`, `failed`, `cancelled`, or `unknown` from run metadata. |
| `trace_closed` | Whether a `trace_end` callback was captured; closure alone does not prove success. |
| `configured_model` | Run-level model setting, if captured. Not a verified response snapshot. |
| `start_time_unix_nano`, `end_time_unix_nano` | Unix timestamps in nanoseconds; null if unavailable. |
| `usage` | Model-span token aggregates, counts of model spans/usage records, and completeness for captured model spans. |
| `content` | Captured prompt, instructions and final answer when opted in; null otherwise. |
| `error` | Run error; free-text message omitted unless content is enabled. |

Missing token usage remains null, not zero. The completeness flag cannot detect
calls that were never captured. Reasoning/cache detail counts are subsets, so do
not add them to totals again.

## Span fields

| Field | Meaning |
|---|---|
| `trace_id` | Run identity. |
| `span_id` | This operation's normalized 16-hex identifier. |
| `parent_span_id` | Parent operation; null for a root. Use this to reconstruct the tree, not array order. |
| `name` | Readable operation label, e.g. `execute_tool get_demo_news`. |
| `kind` | `CLIENT` for remote model calls; `INTERNAL` for agent/tool/framework operations here. |
| `start_time_unix_nano`, `end_time_unix_nano` | Operation timing; subtract and divide by 1,000,000,000 for seconds. |
| `status` | OTel-style status code and optional description. ERROR means an execution error was captured. |
| `attributes` | Standard semantic fields and custom provenance. |
| `events` | Reserved empty list in v1; structured exception events are not implemented. |
| `source_record_indices` | Zero-based positions in the original parsed nonblank JSONL records. |
| `capture_complete` | End snapshot and end timestamp were observed. |

Large nanosecond integers can lose precision if parsed as JavaScript Numbers.
A browser/export adapter must handle that explicitly; this internal Python JSON
is not yet OTLP's wire representation.

## Our custom attributes today

| Attribute | Reason it exists |
|---|---|
| `agent300.source.span_id` | Link normalized spans back to original SDK records. |
| `agent300.source.span_type` | Preserve the source type such as `response`, `agent`, or `function`. |
| `agent300.framework.operation` | Preserve task/turn/unknown framework wrappers without falsely giving them standard GenAI semantics. |
| `agent300.model.source` | Identify model-name fallback provenance. |

The same fact should not get both a custom and a standard name unnecessarily.
We use custom fields for information the mapped standard fields do not express.
Before exporting to an OTel backend, transport/resource/scope metadata and content
schemas still need implementation and validation.

## How to inspect the complete files

Existing examples are `traces/success.normalized.json`,
`traces/failure.normalized.json`, and `traces/legacy.normalized.json`.

To print a new normalization without changing files or making API calls:

```sh
python -m agent300.normalize_trace examples/fixtures/poc-news-recorded.jsonl --provider openai
```

To include the captured run prompt/final answer and tool content:

```sh
python -m agent300.normalize_trace examples/fixtures/poc-news-recorded.jsonl --provider openai --include-content
```

`--include-content` cannot recover data that was never captured. The default raw SDK
exports omit intermediate model inputs/outputs; new opt-in `model_content` records
supplement them. See [MODEL_CONTENT.md](MODEL_CONTENT.md). `--include-raw` embeds
all original records, including content regardless of `--include-content`.
The normalizer does not read `.env` or modify the original traces.

## Per-model content

Per-model content capture is implemented. See [MODEL_CONTENT.md](MODEL_CONTENT.md)
for commands and an explanation of the per-call messages. The additional custom
attributes `agent300.content.available` and `agent300.content.omitted_items` report
whether response content was observed and how many unsupported items were omitted.
With opt-in capture and normalization, model spans also have standard
`gen_ai.input.messages`, `gen_ai.output.messages`, `gen_ai.system_instructions`,
and `gen_ai.response.model` attributes.

The optional groundedness evaluator now uses each final answer and the tool
evidence in its actual model input, with explicit unable-to-assess outcomes for
missing or omitted content. SQLite storage is implemented; OTLP export and SDK
packaging remain future milestones.

## Saved groundedness reports

Optional LLM groundedness reports are separate from this normalized envelope and
its unchanged `evaluations` array. See [GROUNDEDNESS.md](GROUNDEDNESS.md) for their
claim/evidence format, identity links and deterministic validation.

## Explicit demo provenance

Optional `run.demo` carries caller-supplied `{kind, scenario, based_on_trace_id}`
metadata for the controlled news dataset. `kind` is `live` or `synthetic`; the
base reference is the raw source trace ID or null. This is local application
metadata, not an OTel convention. It is included in public run summaries for
origin labeling while prompts and sources remain hidden. See [integration](INTEGRATION.md).

New model captures separately expose `agent300.content.input_omitted_items` and
`agent300.content.output_omitted_items`, alongside the combined omitted count.
Groundedness requires complete source input; omitted output reasoning is not
missing source evidence when the exact final answer is captured.
