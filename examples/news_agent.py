"""First experiment: one news agent, one tool, and local raw SDK traces."""

import argparse
import asyncio

from agents import function_tool

from agent300.experiment import run_captured_agent
from agent300.identity import IDENTITY_FIELDS, add_identity_arguments


@function_tool
def get_demo_news() -> list[dict[str, str]]:
    """Return fictional news fixtures for a tracing experiment, not current news."""
    return [
        {
            "id": "demo-1",
            "title": "Library tests an AI catalog assistant",
            "body": "A fictional library is piloting an assistant to help visitors find books.",
        },
        {
            "id": "demo-2",
            "title": "Research team publishes an agent evaluation dataset",
            "body": "A fictional research team released tasks that measure tool-use reliability.",
        },
    ]


@function_tool(failure_error_function=None)
def fail_demo_news() -> str:
    """Deliberately fail to verify debugging telemetry."""
    raise RuntimeError("Deliberate demo news failure")


async def run_experiment(*, fail_tool=False, capture_content=False, demo=None, **identity):
    tool = fail_demo_news if fail_tool else get_demo_news
    return await run_captured_agent(
        name="Demo News Assistant",
        tools=[tool],
        instructions=(
            f"Call {tool.name} before answering. Summarize each item in one sentence "
            "and cite its id. Clearly label all items as fictional demo data. "
            "Use only the tool's facts."
        ),
        prompt="Give me a brief summary of the demo news.",
        workflow_name="agent300-first-experiment",
        scenario="tool_failure" if fail_tool else "success",
        capture_content=capture_content,
        demo=demo,
        **identity,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fail-tool",
        action="store_true",
        help="Run a deliberate tool failure (makes a paid model request).",
    )
    parser.add_argument(
        "--capture-content",
        action="store_true",
        help="Save model inputs/outputs, tool payloads and run text locally (off by default).",
    )
    add_identity_arguments(parser)
    args = parser.parse_args()
    asyncio.run(
        run_experiment(
            fail_tool=args.fail_tool,
            capture_content=args.capture_content,
            **{key: getattr(args, key) for key in IDENTITY_FIELDS},
        )
    )
