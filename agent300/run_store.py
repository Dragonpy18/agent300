"""Read-only run storage boundary; UI code does not know the file layout."""

import hashlib
from pathlib import Path
from typing import Protocol

from agent300.normalize_trace import normalize_file


class RunStore(Protocol):
    def list_runs(self) -> dict: ...
    def get_run(self, run_id: str, *, include_content: bool = False) -> dict: ...


def summarize_run(result, run_id, file_name):
    run, spans = result["run"], result["spans"]
    starts = [s["start_time_unix_nano"] for s in spans if s["start_time_unix_nano"] is not None]
    ends = [s["end_time_unix_nano"] for s in spans if s["end_time_unix_nano"] is not None]
    start = run["start_time_unix_nano"] or (min(starts) if starts else None)
    end = run["end_time_unix_nano"] or (max(ends) if ends else None)
    agents = [
        s["attributes"].get("gen_ai.agent.name")
        for s in spans
        if s["attributes"].get("gen_ai.agent.name")
    ]
    return {
        "id": run_id,
        "file_name": file_name,
        "agent": agents[0] if agents else "Agent run",
        "status": run["status"],
        "model": run["configured_model"],
        "start_time_unix_nano": start,
        "duration_ms": (end - start) / 1000000 if end is not None and start is not None else None,
        "usage": run["usage"],
        "span_count": len(spans),
        "content_available": any(s["attributes"].get("agent300.content.available") for s in spans),
        **({"demo": run["demo"]} if "demo" in run else {}),
        **{
            key: run.get(key)
            for key in ("project_id", "agent_id", "task_definition_id", "task_instance_id")
        },
    }


class FileRunStore:
    def __init__(self, directory: Path, *, provider=None):
        self.directory = directory.resolve()
        self.provider = provider

    def _files(self):
        if not self.directory.is_dir():
            raise ValueError("Trace directory does not exist")
        # No traversal, subfolders, symlinks or arbitrary path supplied by the browser.
        return {
            hashlib.sha256(p.name.encode()).hexdigest()[:24]: p
            for p in sorted(self.directory.glob("*.jsonl"))
            if p.is_file() and not p.is_symlink()
        }

    def get_run(self, run_id, *, include_content=False):
        path = self._files().get(run_id)
        if path is None:
            raise KeyError("Run not found")
        return normalize_file(path, provider=self.provider, include_content=include_content)

    def list_runs(self):
        runs, issues = [], []
        for run_id, path in self._files().items():
            try:
                result = normalize_file(path, provider=self.provider)
                runs.append(summarize_run(result, run_id, path.name))
            except (ValueError, KeyError, TypeError, OSError) as exc:
                issues.append(
                    {
                        "file_name": path.name,
                        "message": f"Could not load saved trace ({type(exc).__name__})",
                    }
                )
        runs.sort(key=lambda r: r["start_time_unix_nano"] or 0, reverse=True)
        return {"runs": runs, "issues": issues}
