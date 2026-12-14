"""Load the bundled recordings and serve a credential-free local demonstration."""

import argparse
import sqlite3
from pathlib import Path

from agent300.database import SQLiteRunStore
from agent300.normalize_trace import normalize_file
from agent300.viewer import serve

ROOT = Path(__file__).resolve().parents[1]
RECORDINGS = ("poc-news-recorded.jsonl", "poc-news-comparison.jsonl")


def prepare_demo(database):
    """Idempotently import reviewed fictional-data recordings; never reset a DB."""
    store = SQLiteRunStore(Path(database))
    store.initialize()
    ids = []
    for filename in RECORDINGS:
        path = ROOT / "examples" / "fixtures" / filename
        store.import_file(path, provider="openai")
        ids.append(normalize_file(path, provider="openai")["run"]["trace_id"])
    return store, ids


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=ROOT / "data/demo.sqlite3")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--prepare-only", action="store_true", help="Import recordings without starting HTTP"
    )
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    try:
        store, ids = prepare_demo(args.db)
        print(f"Demo ready: {len(ids)} saved executions in {args.db}", flush=True)
        print(
            "Fictional local news. One recorded execution includes a deliberately injected tool failure.",
            flush=True,
        )
        print("No API key or paid requests required.", flush=True)
        if not args.prepare_only:
            serve(store, port=args.port)
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.exit(1, f"Could not start demo: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
