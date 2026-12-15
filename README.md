# Agent300: AI Agent Observability

**Inspect what an AI agent did, then investigate potential problems using recorded evidence.**

![Agent300 showing an execution sequence, recorded tool failure, and selected-action details](docs/images/execution_example.png)

*Inspect model and tool calls, recorded failures, and action details in the local execution workspace.*

Agent300 is a locally runnable observability prototype for individual developers.
It captures agent executions, presents model and tool calls as an inspectable
sequence, and connects behavioral findings to the actions that support them.
The emphasis is on making an execution understandable without treating a final
answer—or an automated evaluation—as proof that everything worked.

The current implementation supports the OpenAI Agents SDK. It includes a local
viewer, SQLite storage, deterministic behavioral checks, optional LLM-based
answer-grounding evaluations, and descriptive comparisons between matching runs.
It is an early source-based project, not a hosted platform or a stable public SDK.

## Try it without an API key

Requirements: **Python 3.10+**. Node.js is only needed for frontend development checks;
there is no frontend build step.

Clone this repository and run these commands from its root:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m agent300.demo
```

On Windows, create the environment with `py -m venv .venv` and activate it using
`.venv\Scripts\Activate.ps1` in PowerShell, then use the same `python` commands.

Open **http://127.0.0.1:8765**. To use a different port, add `--port 8766`.
Stop the server with Ctrl+C.

The demo imports two bundled recordings into `data/demo.sqlite3` without resetting
an existing database. Both are real model executions over **fictional local news
sources**: one includes a deliberately injected retrieval failure and retry; the
other completes without a recorded call error. No live search, API key, paid call,
or external service is required to replay them. They demonstrate behavior rather
than benchmark performance.

In the viewer:

1. Select an execution and follow the sequence of model and tool calls.
2. Select an action to inspect its timing and recorded status.
3. Enable **Show recorded content** for inputs, outputs and available error details.
4. Use **Inspect evidence** to jump from a failure notice to the relevant action.
5. Open **Analysis** or **Compare runs** for additional context.

SDK wrapper spans and technical attributes remain available through disclosures.
The recordings do not include a saved grounding evaluation; the viewer reports
that as **Not evaluated**, rather than assigning a score.

## What it does

| Capability | Current behavior |
| --- | --- |
| Execution capture | Local JSONL records of agent, model and tool activity, timestamps, errors and available token usage. Content capture is opt-in. |
| Trace inspection | A chronological action sequence, optional SDK hierarchy, selected-action details, and readable recorded payloads. |
| Behavioral analysis | Deterministic checks for equivalent repeated tool calls, result changes, recorded failures and possible retries. Findings link to relevant spans. |
| Answer grounding | An explicit, separate LLM evaluation of factual claims against captured tool evidence, followed by quotation/structure validation in code. |
| Run comparison | Selected metrics versus the arithmetic mean of matching completed recorded runs, including the selected run and runs from either time direction. |
| Local storage | Idempotent SQLite imports behind a storage interface; direct file-backed viewing is also supported. |

Behavioral rules distinguish observed facts from interpretations. A recorded error
is a span status; a **possible retry** is an inference from matching arguments and
call ordering. Expected repetition can be declared using a tool policy. These
checks do not determine intent or prove that an action succeeded at the application
level.

Grounding evaluations label extracted claims as **supported**, **contradicted**, or
**insufficient evidence**, with source quotations. Code calculates the supported
claim fraction and the viewer summarizes it with a percentage and status. This is
source faithfulness, not confidence, real-world fact checking, or automatic proof
of correctness. Claims and judgments can be wrong. Evaluation results are saved;
opening or refreshing the viewer never makes a model call.

Comparisons use matching project, agent, task, model, prompt/instructions and
captured tool evidence. Synthetic runs do not contribute to the average, and
missing metrics are not treated as zero. A difference is descriptive; automatic
statistical anomaly detection is not implemented.

## Architecture

```mermaid
flowchart LR
    A[Agent + tools] --> B[SDK capture adapter]
    B --> C[Raw JSONL]
    C --> D[Normalizer]
    D --> E[RunStore: files or SQLite]
    E --> F[Local HTTP viewer]
    E --> G[Behavior rules and run comparison]
    G --> F
    E --> H[Explicit grounding evaluation]
    H --> I[Validated saved report]
    I --> F
```

The capture adapter records SDK events without embedding news or document logic.
The normalizer turns those records into a versioned run/span format with source
provenance and explicit coverage gaps. Storage and analysis consume that format,
so the viewer does not need to understand SDK exports or raw filenames.

The normalized data uses OpenTelemetry concepts and selected GenAI attributes,
with the reviewed convention revision recorded in each document. It is an
**application format, not OTLP**, and does not claim full OpenTelemetry compliance.
Grounding reports are separate versioned artifacts linked to trace and input
fingerprints, so evaluating a run does not rewrite its execution history.

The UI is plain HTML, CSS and JavaScript served by Python's standard HTTP server.
This keeps the local tool easy to run and avoids a separate application server,
frontend build pipeline or hosted infrastructure. It is intentionally a small
prototype; the server is not designed for public deployment or multiple tenants.

```text
agent300/       Capture, normalization, storage, analysis and local viewer
  web/          Browser interface; no runtime JavaScript dependencies
examples/       News and document agents, fictional corpus and reviewed recordings
schemas/        Versioned normalized-data and analysis contracts
tests/         Offline Python and frontend logic tests
scripts/       Publication checks
docs/          Architecture, integration and technical references
```

See [architecture and design decisions](docs/ARCHITECTURE.md) for the boundaries,
tradeoffs and extension points.

## Capture your own agent

Replaying recordings does not require credentials. Live runs and explicit LLM
judges do. Copy the template and configure it locally:

```sh
cp .env.example .env
```

Set `OPENAI_API_KEY` and choose an `OPENAI_MODEL` available to your API project.
`GROUNDEDNESS_MODEL` optionally selects a separate evaluator model. API usage is
billed by the provider; the project does not assume account credits or a specific
model's availability. Never commit `.env`.

For an existing example:

```sh
python -m examples.news_agent --capture-content \
  --project-id my-project --agent-id news-assistant \
  --task-definition-id news-summary --task-instance-id first-run
```

The command prints a new trace path. Import that file and open your database:

```sh
python -m agent300.database --db data/my-runs.sqlite3 import traces/YOUR_RUN.jsonl --provider openai
python -m agent300.viewer --db data/my-runs.sqlite3
```

Content capture and viewing are separate opt-ins. Omitting `--capture-content`
still records execution metadata, but cannot later recover missing prompts or
results. Grounding and some behavioral checks require captured content.

To instrument a different application, the internal
`agent300.experiment.run_captured_agent` helper accepts an agent name,
instructions, tools, prompt and identity fields. The news and document agents use
the same helper and analysis pipeline. See [integrating an agent](docs/INTEGRATION.md)
for a complete example and lower-level adapter options. The helper currently
replaces process-wide SDK trace processors and is intended for sequential local
runs, not unrelated concurrent agents in one process.

Task definitions identify recurring work; task instances identify occurrences,
and trace IDs identify execution attempts. A shared task definition alone does
not make two inputs comparable.

## Optional evaluation and inspection

Evaluate a captured answer explicitly:

```sh
python -m agent300.groundedness traces/YOUR_RUN.jsonl
```

This sends captured answer/source content to the configured evaluator API.
Completed results with matching input, prompt and model configuration are reused;
`--force` requests another evaluation. Reports stay under `data/groundedness/`.
Missing evidence or evaluator failure produces no grounding score.

Other offline tools:

```sh
python -m agent300.inspect_trace traces/YOUR_RUN.jsonl --show-model-content
python -m agent300.analysis traces/YOUR_RUN.jsonl --include-content
python -m agent300.normalize_trace traces/YOUR_RUN.jsonl --provider openai --include-content
```

Technical references: [data format](docs/NORMALIZED_DATA.md),
[OpenTelemetry mapping](docs/OTEL_MAPPING.md), [storage](docs/STORAGE.md),
[behavior rules](docs/ANALYSIS.md), [grounding](docs/GROUNDEDNESS.md),
[comparison](docs/COMPARISON.md), and [viewer](docs/VIEWER.md).

## Privacy and local data

`.env`, generated traces, databases, evaluations, virtual environments and local
editor files are excluded from Git. The included example recordings contain only
reviewed fictional demo content. Known API-key values and recognizable OpenAI key
strings are redacted during capture, but this is not a general sensitive-data
scrubber: tool results can still contain private information.

The viewer binds to `127.0.0.1` and has no authentication. Keep it local. Explicit
live model/evaluator calls send their inputs to the model provider; local trace
storage does not make those API requests offline.

Before publishing changes, run `python scripts/audit_public.py` and review what
Git will include. The audit checks publishable files without printing matching
secrets; it is a guardrail, not a guarantee or a Git-history scanner. See
[security and data handling](SECURITY.md).

## Development

```sh
python -m pip install -e ".[dev]"
python -m unittest discover -s tests
ruff check .
ruff format --check .
```

For frontend checks, use Node.js 22+:

```sh
npm ci
npm test
npm run format:check
```

Tests are offline and make no paid model calls. They cover normalization and
schemas, content gating/redaction, storage imports, analysis evidence, comparison
cohorts, evaluator validation, and frontend navigation/status rules. GitHub Actions
runs the checks and a credential-free demo smoke test. Contribution guidelines are
in [CONTRIBUTING.md](CONTRIBUTING.md).

## Current scope and roadmap

Working today: one SDK capture adapter, two example agent applications, a local
inspection UI, rule-based behavioral findings, optional grounding evaluations,
and descriptive comparisons. The examples are intentionally small. They do not
establish evaluator accuracy, detection rates, or performance claims.

Next directions:

- Expand analysis with representative labeled examples and clearer uncertainty.
- Improve investigation workflows, execution comparison and interface accessibility.
- Stabilize the integration boundary and test another agent framework before
  offering a public SDK.
- Improve storage/query efficiency as run collections grow.
- Explore OTLP export and additional evaluator signals with explicit provenance.

The immediate goal is a dependable local inspection tool. Hosted deployment,
authentication, multi-user operation, arbitrary framework support, multimodal
capture, and automatic anomaly thresholds are outside the current release.

## License

MIT; see [LICENSE](LICENSE). Vendored OpenTelemetry test schemas retain their
Apache-2.0 license and attribution in [tests/schemas](tests/schemas/README.md).
