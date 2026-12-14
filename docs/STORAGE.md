# SQLite storage and task identity

## Ready to use

Databases are local generated artifacts, not part of the repository. Run
`python -m agent300.demo` for the public recordings, or import your own capture:

```sh
python -m agent300.database --db data/my-runs.sqlite3 import traces/YOUR_RUN.jsonl --provider openai
python -m agent300.viewer --db data/my-runs.sqlite3
```

The import creates the schema if needed and is idempotent. Stop an older viewer
before reusing its port, or add `--port 8766`. Without `--db`, the viewer reads raw
files. `--provider` applies to normalization/import, not database-backed viewing.

## Identity hierarchy

These are application-owned fields on `run`, not new OpenTelemetry attributes:

| Field | Meaning | Example |
|---|---|---|
| `project_id` | Application/project boundary | `agent300-dev` |
| `agent_id` | Stable caller-chosen agent identity, not its display label | `news-assistant` |
| `task_definition_id` | Recurring job/use case; the cohort for future baselines | `daily-ai-digest` |
| `task_instance_id` | One occurrence of that task; shared by retries | `digest-2026-11-12` |
| `trace_id` | One execution attempt; already unique in our normalized data | Different for every attempt |

Daily digests share a definition. Different days can have separate instances;
retries for one day share its instance. Task IDs are labels supplied by the
caller, not guessed from prompts, dates, tools or agent names. An instance
requires a definition. IDs are nonblank strings up to 256 characters.

The four fields are optional additive v1 schema fields. Missing identity remains
null. A task definition is not a stable global identifier by itself: compare runs
within their project and agent context. Agent/model versions and input features
are still needed before designing trustworthy anomaly baselines. Descriptive workload comparisons are implemented separately; this storage layer
does not assign anomaly verdicts.

## Capture a new identified run

This command makes paid model requests:

```sh
python -m examples.news_agent --capture-content \
  --project-id agent300-dev \
  --agent-id news-assistant \
  --task-definition-id daily-ai-digest \
  --task-instance-id digest-2026-11-12
```

The example still uses fictional news; the IDs above demonstrate grouping only.
For another attempt at that same work, reuse the identity flags. For another
occurrence, keep the definition and change the instance. For unrelated work,
choose a different definition. Capture does not automatically write the database.

## Import or refresh saved runs

```sh
python -m agent300.database import traces --provider openai
```

This initializes a missing database and imports regular JSONL files. It preserves
content that was already captured, stores no raw-record copy, and makes no API
calls. Import is explicit; after a new agent run, import and then refresh the
viewer. Normalized JSON copies are ignored. Use `--db` before the subcommand to
choose a different database:

```sh
python -m agent300.database --db data/experiment.sqlite3 init
python -m agent300.database --db data/experiment.sqlite3 import traces --provider openai
```

Each import uses the normalized trace ID as the primary key. Repeating an
identical import is unchanged. A renamed source can update its filename but
cannot create another row for the same trace. Unknown identity never erases
previously assigned identity. Explicit backfill is supported on a single file:

```sh
python -m agent300.database import traces/SELECTED_RUN.jsonl \
  --task-definition-id daily-ai-digest
```

Only do this after deciding the run actually belongs in that group. Flags on a
directory import apply to every file; do not use them for unrelated historical
runs. A conflicting identity is rejected rather than silently reassigned.
Changed source bytes for an existing trace are rejected to protect captured
history. Reclassification/history replacement is not implemented. Files without
`trace_end` are rejected until closed. Other malformed files are reported per
file; valid imports remain committed and the CLI returns nonzero if any fail.
Legacy closed files without `run_end` retain unknown execution status.

## Query task history

```sh
python -m agent300.database list \
  --project-id agent300-dev --agent-id news-assistant \
  --task-definition-id daily-ai-digest
```

Add `--task-instance-id digest-2026-11-12` to see attempts for one occurrence.
The Python interface is `SQLiteRunStore.list_runs(**identity_filters)`.
Filters use parameterized SQL. The viewer exposes task-group
controls; identity is present in the returned run data and query CLI.

## Storage contract

One `runs` table contains indexed identity, start time and status columns, source
filename/fingerprint, import time, and JSON projections. `document_json` preserves
the normalized record with captured content; `public_document_json` is produced
by the same normalizer with content omitted. `get_run(..., include_content=False)`
uses the latter, so the existing browser toggle retains its behavior. There are
no span/attribute tables, ORM, hosted services or background ingestion.

The database contains opted-in application content, even when hidden in the UI.
It stays local in ignored `data/`; this is not encryption or general redaction.
The viewer never loads `.env`. Original traces are untouched and remain the
source for reimporting into a new schema or database.

`PRAGMA user_version=1` records the SQLite schema version, distinct from the
normalized JSON contract and OpenTelemetry conventions. Initialization is
idempotent; unsupported versions/unrelated databases fail rather than being
modified. Future changes need an explicit migration or a new database/reimport.
Per-operation connections allow threaded local reads. Imports are transactional
per run. The viewer opens the database read-only and does not create a missing
one. Backup the database while the viewer/importer are stopped by copying the
file; no background writer is installed.

## Checks and next step

```sh
python -m unittest discover -s tests -v
```

Tests cover duplicate/renamed imports, persistence, content omission, identity
backfill/conflicts, cohort queries, partial captures, version guards, and HTTP
retrieval through SQLite. Next: the repeated-tool-call detector, operating within
one run first. Cross-run anomaly baselines should follow an explicit methodology.
