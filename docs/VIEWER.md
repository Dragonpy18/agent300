# Local viewer

Run `python -m agent300.demo` to import the two public recordings and start the
viewer, or `python -m agent300.viewer --db data/my-runs.sqlite3` to inspect your own
imported database. Add `--port 8766` if the default port is already occupied.
The file-backed alternative is `python -m agent300.viewer --traces traces --provider openai`.

The viewer is read-only and makes no model requests. Choose a project/task and
execution, then select a model or tool action. SDK wrappers can be shown using
**SDK spans**. **Show recorded content** explicitly retrieves captured payloads;
it cannot recover content omitted during capture. Technical attributes are in a
disclosure. Long payloads wrap in bounded scroll areas.

An error notice links to the recorded action. The inspector separates the span's
status/message from a rule interpretation such as possible retry. The SDK may
redact exception details; the tool does not invent a root cause.

Analysis is below the main inspector: behavioral rules, saved answer-grounding
reports and descriptive run comparisons remain separate. Missing evaluation or
comparison data is reported honestly, without decorative scores.

Normal deep links use `?run=RUN_ID&step=SPAN_ID&content=1`. A link explicitly opting
into content loads recorded text. Links preserve the action across reloads. In file
mode the run-list ID is a file-derived identifier, while the normalized trace ID is
still visible in the document. Use the ID from `/api/runs` for requests.

## Read-only API

| Endpoint | Result |
| --- | --- |
| `/api/runs?review=1` | Run summaries and content-free behavioral review counts |
| `/api/runs/ID` | Normalized metadata; `?content=1` opts into payloads |
| `/api/runs/ID/analysis` | Behavioral report from saved content; `?metadata_only=1` limits coverage |
| `/api/runs/ID/groundedness` | Latest matching saved evaluation metadata/counts; `?content=1` adds claims/evidence |
| `/api/runs/ID/comparison` | Descriptive mean/differences for matching recorded runs |

Nanosecond timestamps are transported as decimal strings to avoid JavaScript
number precision loss. Analysis and document responses are checked for matching
source identity before rendering. Static serving uses an explicit asset allowlist.
There is no endpoint that triggers a paid evaluation or reads an arbitrary file.

The stdlib server and on-demand scans suit a small local dataset, not production
hosting. Grounding details are in [GROUNDEDNESS.md](GROUNDEDNESS.md), comparison policy
in [COMPARISON.md](COMPARISON.md), and privacy boundaries in [../SECURITY.md](../SECURITY.md).
