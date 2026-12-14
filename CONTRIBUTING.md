# Contributing

Agent300 is an early local tool. Small, reviewable improvements are welcome,
especially around analysis validation, the inspection workflow and framework
adaptability. Discuss a large architectural change in an issue first.

## Setup and checks

Work from a source checkout using Python 3.10+:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
python -m unittest discover -s tests
ruff check .
ruff format --check .
python scripts/audit_public.py
```

For frontend work, use Node.js 22+:

```sh
npm ci
npm test
npm run format:check
```

Run `ruff format .` and `npm run format` to apply formatting. The browser assets
are served directly; `python -m agent300.demo` starts the credential-free demo.
No paid calls belong in automated tests or CI.

## Design expectations

- Keep SDK capture, normalized history, persistence, derived analysis and UI policy
  separate. Agent-specific business logic belongs in examples or the application.
- Preserve source provenance and explicit missing-data states. Do not infer success
  from a completed execution or fabricate absent content.
- Ground findings in span references and keep recorded facts distinct from heuristic
  interpretations and model judgments.
- Treat normalized-contract or database changes as compatibility decisions; update
  schemas, reference docs and relevant fixtures together.
- Add meaningful regression tests for behavior changes. Use fictional fixtures and
  mock model calls. Avoid tests that simply restate an implementation detail.
- Keep dependencies purposeful. The viewer should remain runnable without Node or
  a frontend build.

A pull request should explain the problem, resulting behavior and checks performed.
Do not commit `.env`, generated traces/databases/reports, virtual environments or
private payloads. Preserve the attribution/license of vendored schemas. See
[SECURITY.md](SECURITY.md) before sharing a reproduction.

## Publishing your checkout

If this checkout is not yet a Git repository, run `git init`, then audit before
staging. Review `git status` and `git diff --cached` before committing. Add your own
GitHub remote and push when ready; creating a public repository or pushing is not
part of the local setup process.
