"""Small shared Agents SDK experiment harness; no storage/UI/evaluator dependency.

Captures one explicitly configured agent run. This is an internal integration
boundary, not a public SDK. The CLI caller owns importing and evaluation.
"""

import asyncio
import os
from datetime import datetime, timezone
from pathlib import Path

from agents import Agent, RunConfig, Runner, set_trace_processors, trace
from dotenv import load_dotenv

from agent300.identity import validate_identity
from agent300.telemetry import JsonlTraceProcessor

ROOT = Path(__file__).resolve().parents[1]


async def run_captured_agent(
    *,
    name,
    instructions,
    tools,
    prompt,
    workflow_name,
    scenario,
    capture_content=False,
    demo=None,
    max_turns=4,
    **identity,
):
    identity = validate_identity(identity)
    load_dotenv(ROOT / ".env")
    if not os.getenv("OPENAI_API_KEY"):
        raise SystemExit("Set OPENAI_API_KEY in .env first; see README.md.")
    if os.getenv("OPENAI_AGENTS_DISABLE_TRACING", "").lower() in {"1", "true"}:
        raise SystemExit("Unset OPENAI_AGENTS_DISABLE_TRACING for this experiment.")

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output_path = ROOT / "traces" / f"run-{stamp}.jsonl"
    # Replace the default trace exporter: trace records stay in our local file.
    processor = JsonlTraceProcessor(
        output_path, capture_content=capture_content, secrets=(os.getenv("OPENAI_API_KEY"),)
    )
    set_trace_processors([processor])
    model = os.getenv("OPENAI_MODEL")
    if not model or model == "your-model-id":
        raise SystemExit("Set OPENAI_MODEL in .env to a model available to your API project.")
    agent = Agent(name=name, model=model, instructions=instructions, tools=tools)
    print(f"Trace output: {output_path}")
    with trace(workflow_name) as workflow:
        metadata = {
            **identity,
            **({"demo": demo} if demo is not None else {}),
            "schema_version": 1,
            "capture_content": capture_content,
            "trace_id": workflow.trace_id,
            "model": model,
            "prompt": prompt,
            "instructions": agent.instructions,
            "scenario": scenario,
            "started_at": datetime.now(timezone.utc).isoformat(),
        }
        processor.record("run_start", metadata)
        try:
            result = await Runner.run(
                agent,
                prompt,
                max_turns=max_turns,
                run_config=RunConfig(trace_include_sensitive_data=capture_content),
            )
        except BaseException as exc:
            processor.record(
                "run_end",
                {
                    "trace_id": workflow.trace_id,
                    "status": "cancelled"
                    if isinstance(exc, (KeyboardInterrupt, asyncio.CancelledError))
                    else "failed",
                    "ended_at": datetime.now(timezone.utc).isoformat(),
                    "error": {"type": type(exc).__name__, "message": str(exc)},
                    "final_output": None,
                },
            )
            raise
        else:
            processor.record(
                "run_end",
                {
                    "trace_id": workflow.trace_id,
                    "status": "completed",
                    "ended_at": datetime.now(timezone.utc).isoformat(),
                    "error": None,
                    "final_output": result.final_output,
                },
            )
            print(result.final_output)
    return output_path
