# Integrating an agent

The supported integration is the OpenAI Agents SDK. Agent300 is installed in
editable mode from this checkout; these interfaces are internal and may evolve.
Configure `OPENAI_API_KEY` and `OPENAI_MODEL` in local `.env` first. Do not import
the example tools into a production agent as if they were real data sources.

The shared helper wraps a single agent run, writes SDK capture records, and returns
the trace path. Application code controls database import and paid evaluation.

```python
import asyncio
from pathlib import Path

from agents import function_tool
from agent300.database import SQLiteRunStore
from agent300.experiment import run_captured_agent


@function_tool
def lookup_policy(policy_id: str) -> dict:
    """Read a policy from a small fictional demonstration catalog."""
    if policy_id != "borrowing":
        return {"found": False}
    return {"found": True, "max_books": 3, "loan_days": 14}


async def main():
    path = await run_captured_agent(
        name="Policy Assistant",
        tools=[lookup_policy],
        instructions="Call lookup_policy before answering. Use only returned facts.",
        prompt="What does the borrowing policy allow?",
        workflow_name="policy-qa",
        scenario="standard",
        capture_content=True,
        project_id="my-project",
        agent_id="policy-assistant",
        task_definition_id="policy-question",
        task_instance_id="borrowing-example",
    )
    store = SQLiteRunStore(Path("data/my-agent.sqlite3"))
    store.initialize()
    store.import_file(path, provider="openai")
    print(path)


if __name__ == "__main__":
    asyncio.run(main())
```

Open `python -m agent300.viewer --db data/my-agent.sqlite3`. For an explicit paid
judge, run `python -m agent300.groundedness traces/YOUR_RUN.jsonl`.

The helper installs process-wide trace processors. Use it for sequential local
runs; it can interfere with unrelated tracing in the same process. It does not
manage deployment, application retries, concurrency or provider credentials for
your tools. Failures are re-raised after a failed-run record is written.

`project_id` groups the application, `agent_id` identifies the agent,
`task_definition_id` describes recurring work, and `task_instance_id` describes
one occurrence. Execution attempts have distinct trace IDs. Callers assign these
identities; Agent300 does not infer them from names or timestamps.

For lower-level integration, `JsonlTraceProcessor` is the SDK adapter. It writes
SDK trace/span events and supported model-content records. Normalization also
expects run-start/end metadata from the helper; merely attaching a processor does
not establish complete run identity or a captured final answer. Read
`experiment.py` before bypassing that lifecycle, and test the resulting capture
against `schemas/normalized_trace.schema.json`.

Content capture supports text and local function calls/results. It deliberately
omits reasoning/encrypted blobs and unsupported media. General private-data
redaction, other frameworks, distributed context propagation and OTLP export need
additional work; they are not implied by the current helper.
