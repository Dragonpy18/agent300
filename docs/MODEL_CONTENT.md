# Per-model content capture

## Run and inspect

```sh
python -m examples.news_agent --capture-content
python -m agent300.inspect_trace examples/fixtures/poc-news-recorded.jsonl --show-model-content
python -m agent300.normalize_trace examples/fixtures/poc-news-recorded.jsonl --provider openai --include-content
```

The first command makes paid API requests. The inspection and normalization
commands are offline. Use the new filename printed by your run.
`traces/content.normalized.json` is a saved, verified example.

## What changed

`agent300/telemetry.py` owns the processor, separate from the news agent. It observes the
SDK's existing response spans and their public `input`/`response` fields.
It appends a `model_content` record keyed by `trace_id` and **source** `span_id`.
There are no extra model spans, replayed requests, HTTP-header captures, or
correlation by ordering. Failed calls without a response get `available=false`;
the SDK may also omit their input, so we never invent it from the run prompt.

The record holds the supported SDK-boundary input, output, returned model name,
instructions, response ID, and omitted-item count. It is not a wire-level HTTP
request dump. Provider-side conversation state is not reconstructed. The scope is
our pinned SDK's Responses model integration; generation spans/other providers
need dedicated adapters. If SDK data inclusion is disabled externally, availability
will reflect that rather than silently bypassing the SDK's policy.

`agent300/model_messages.py` maps content into:

- `gen_ai.input.messages`: user/assistant history and tool results for that call.
- `gen_ai.output.messages`: one Responses candidate, combining its message/tool-call parts.
- `gen_ai.system_instructions`: the instructions returned on the response.
- `gen_ai.response.model`: the returned model name, separate from configured request model.

Tool-call parts use `id`, `name` and parsed `arguments`. Tool-result parts use the
matching `id` and `response`. Text parts use `type=text` and `content`. Refusals
use a provider-specific `openai.refusal` part. The pinned upstream schemas in
`tests/schemas` validate these shapes offline; see their README and license.

In the verified two-call example, the first model requests `get_demo_news`.
The second model input contains that call and its tool result, and its output
contains the final answer. We can now inspect the evidence present at each call,
rather than assuming that every model saw the original run prompt alone.

## Content controls and limitations

Capture is **off by default**: run prompt/instructions/final output, tool payloads
and error text are omitted from new JSONL files. Metadata, timing and usage remain.
Terminal output still prints the final answer for the developer.
`--capture-content` enables SDK data inclusion and our local allowlisted capture.
Existing trace files are not rewritten.

Normalization has a separate `--include-content` flag: capture allows saving;
normalization allows including saved content in the resulting JSON.
`--include-raw` embeds all original captured records and can include their content.
None of these flags recovers data that was never captured.

Only text, refusal, function-call and string function-result items are supported.
Images, audio, files, reasoning/encrypted items, and unknown blocks are omitted;
`agent300.content.omitted_items` reports omissions. `agent300.content.available`
means a response object was observed, not that every payload type was retained.
For an availability/omission problem, avoid treating the trace as complete evidence.

Credentials are never read from request headers/client objects. Before writing,
known configured API-key values and recognizable OpenAI key strings are redacted,
including when echoed in text. This is not general PII or arbitrary-secret
redaction: opted-in prompts/tool data may contain other sensitive information.
This policy is intended for our local demo, not production compliance.

Optional grounding evaluation uses the captured final answer and tool evidence;
see [GROUNDEDNESS.md](GROUNDEDNESS.md). Execution completion does not establish
answer quality. A stable distributed SDK and OTLP export remain future work.
