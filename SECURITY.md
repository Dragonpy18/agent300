# Security and data handling

Agent300 is a local development prototype, not an authenticated hosted service.
The viewer binds to `127.0.0.1`; do not expose it through a public interface or
reverse proxy without adding appropriate access controls and reviewing the design.

## What stays local

Generated JSONL traces, databases, evaluator reports and development notes belong
under ignored `traces/` and `data/`. Configuration and credentials belong in `.env`
or the process environment. `.env.example` contains placeholders only.

Content capture is opt-in and can record prompts, source documents, tool arguments,
results, answers and errors. The UI's content toggle controls retrieval/display,
not whether that information already exists on disk. Disabling a checkbox does
not sanitize a capture file or database.

Capture replaces known API-key values and recognizable OpenAI key strings.
That does not detect every credential, personal detail or business secret. Review
your tools' outputs and any recordings you intend to share. The bundled recordings
contain fictional source material and are explicitly designated public examples;
do not add your own captures to the public fixtures directory without review.

Local storage does not make live model requests offline. Running an agent sends
its inputs to the configured provider; explicitly running groundedness evaluation
sends the captured answer/evidence to the evaluator provider. Viewing and offline
analysis do not make model calls.

## Before publishing

```sh
python scripts/audit_public.py
git status --short
git diff --cached --stat
```

The audit checks tracked and non-ignored files for local data paths, known token
patterns, private keys, configured credential values and private absolute paths.
It never prints matching content. Before Git is initialized it scans the source
tree using a conservative exclusion list. It does not scan history or guarantee
that arbitrary sensitive data has been removed.

Ignored files can still be tracked if they were committed earlier or force-added.
If a real credential has been exposed, revoke/rotate it with the provider; removing
it from the working tree alone does not remove it from existing Git history.

## Reporting a problem

For non-sensitive bugs, open an issue with a minimal fictional reproduction.
Do not attach raw private traces, `.env`, database files or evaluator reports.
For a vulnerability involving private data, use the repository's private
vulnerability-reporting channel if enabled. If none is available, open a minimal
issue requesting a private contact without disclosing exploit details or data.
There is no promised response time or production support commitment.
