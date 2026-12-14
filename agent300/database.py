"""SQLite RunStore and explicit offline import CLI. No model requests."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from agent300.identity import IDENTITY_FIELDS, add_identity_arguments, validate_identity
from agent300.normalize_trace import normalize_file
from agent300.run_store import summarize_run

SCHEMA_VERSION = 1
DEFAULT_DB = Path(__file__).resolve().parents[1] / "data" / "agent300.sqlite3"
DDL = """
CREATE TABLE runs (
    trace_id TEXT PRIMARY KEY,
    project_id TEXT,
    agent_id TEXT,
    task_definition_id TEXT,
    task_instance_id TEXT,
    start_time_unix_nano INTEGER,
    status TEXT NOT NULL CHECK(status IN ('completed','failed','cancelled','unknown')),
    source_file_name TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    summary_json TEXT NOT NULL,
    public_document_json TEXT NOT NULL,
    document_json TEXT NOT NULL,
    imported_at TEXT NOT NULL
);
CREATE INDEX runs_task ON runs(project_id, agent_id, task_definition_id, start_time_unix_nano);
CREATE INDEX runs_instance ON runs(project_id, task_definition_id, task_instance_id);
CREATE INDEX runs_started ON runs(start_time_unix_nano);
CREATE INDEX runs_status ON runs(status);
"""


class SQLiteRunStore:
    def __init__(self, path: Path):
        self.path = path.resolve()

    def _connect(self, *, write=False):
        # Viewer never implicitly creates an empty database from a typo.
        connection = sqlite3.connect(
            self.path.as_uri() + ("?mode=rw" if write else "?mode=ro"), uri=True, timeout=10
        )
        connection.row_factory = sqlite3.Row
        if connection.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            connection.close()
            raise ValueError(
                "Unsupported database schema version; use a compatible application or a new database"
            )
        return connection

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=10)) as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version == SCHEMA_VERSION:
                return
            if version != 0:
                raise ValueError("Unsupported database schema version")
            tables = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            if tables:
                raise ValueError("Refusing to initialize an unrelated database")
            # Schema plus version are committed atomically; future versions need explicit migrations.
            connection.executescript(
                f"BEGIN IMMEDIATE;\n{DDL}\nPRAGMA user_version={SCHEMA_VERSION};\nCOMMIT;"
            )

    def check(self):
        with closing(self._connect()) as connection:
            connection.execute("SELECT trace_id FROM runs LIMIT 1")

    def import_file(self, path: Path, *, provider=None, **identity):
        # Preserve captured content locally, but never embed raw records. HTTP retrieval
        # chooses the precomputed public projection unless content was explicitly requested.
        document = normalize_file(path, provider=provider, include_content=True)
        public = normalize_file(path, provider=provider, include_content=False)
        if document["source"]["sha256"] != public["source"]["sha256"]:
            raise ValueError("Source changed during import; retry after capture finishes")
        if not document["run"]["trace_closed"]:
            raise ValueError("Trace is still open; wait for trace_end before importing")
        overrides = {
            key: value
            for key, value in identity.items()
            if key in IDENTITY_FIELDS and value is not None
        }
        for key, value in overrides.items():
            recorded = document["run"].get(key)
            if recorded is not None and recorded != value:
                raise ValueError(f"Explicit {key} conflicts with recorded identity")
        chosen = {**{key: document["run"].get(key) for key in IDENTITY_FIELDS}, **overrides}
        trace_id = document["run"]["trace_id"]
        with closing(self._connect(write=True)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            previous = connection.execute(
                "SELECT * FROM runs WHERE trace_id=?", (trace_id,)
            ).fetchone()
            if previous and previous["source_sha256"] != document["source"]["sha256"]:
                raise ValueError(
                    "Source differs from the existing trace; refusing to replace captured history"
                )
            if previous:
                for key in IDENTITY_FIELDS:
                    if previous[key] is not None:
                        if chosen[key] is not None and chosen[key] != previous[key]:
                            raise ValueError(
                                f"{key} conflicts with the existing run; reclassification is not automatic"
                            )
                        chosen[key] = previous[key]
            chosen = validate_identity(chosen)
            document["run"].update(chosen)
            public["run"].update(chosen)
            summary = summarize_run(document, trace_id, path.name)
            # Sorting/projection are derived from observed timing, with a legacy fallback.
            encoded = json.dumps(document, sort_keys=True, ensure_ascii=False)
            encoded_public = json.dumps(public, sort_keys=True, ensure_ascii=False)
            if (
                previous
                and previous["document_json"] == encoded
                and previous["public_document_json"] == encoded_public
            ):
                return "unchanged"
            values = (
                trace_id,
                *(chosen[key] for key in IDENTITY_FIELDS),
                summary["start_time_unix_nano"],
                document["run"]["status"],
                path.name,
                document["source"]["sha256"],
                json.dumps(summary),
                encoded_public,
                encoded,
                datetime.now(timezone.utc).isoformat(),
            )
            connection.execute(
                """INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(trace_id) DO UPDATE SET
                project_id=excluded.project_id,agent_id=excluded.agent_id,
                task_definition_id=excluded.task_definition_id,task_instance_id=excluded.task_instance_id,
                start_time_unix_nano=excluded.start_time_unix_nano,status=excluded.status,
                source_file_name=excluded.source_file_name,source_sha256=excluded.source_sha256,
                summary_json=excluded.summary_json,public_document_json=excluded.public_document_json,
                document_json=excluded.document_json,imported_at=excluded.imported_at""",
                values,
            )
            return "updated" if previous else "inserted"

    def get_run(self, run_id, *, include_content=False):
        column = "document_json" if include_content else "public_document_json"
        with closing(self._connect()) as connection:
            row = connection.execute(
                f"SELECT {column} FROM runs WHERE trace_id=?", (run_id,)
            ).fetchone()
            if row is None:
                raise KeyError("Run not found")
            return json.loads(row[0])

    def list_runs(self, **identity):
        clauses, values = [], []
        for key, value in identity.items():
            if key not in IDENTITY_FIELDS:
                raise ValueError("Unknown identity filter")
            if value is not None:
                clauses.append(f"{key}=?")
                values.append(value)
        query = "SELECT summary_json FROM runs"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY start_time_unix_nano DESC, trace_id"
        with closing(self._connect()) as connection:
            rows = connection.execute(query, values).fetchall()
            return {"runs": [json.loads(row[0]) for row in rows], "issues": []}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Create schema, or verify the existing schema version")
    importer = commands.add_parser(
        "import", help="Import saved raw JSONL; preserves already-captured content locally"
    )
    importer.add_argument("source", type=Path, help="A JSONL file or directory of JSONL files")
    importer.add_argument("--provider")
    add_identity_arguments(importer)
    listing = commands.add_parser(
        "list", help="List saved runs, optionally filtered by explicit identity"
    )
    add_identity_arguments(listing)
    args = parser.parse_args()
    store = SQLiteRunStore(args.db)
    try:
        if args.command == "init":
            store.initialize()
            print(f"Database ready: {store.path} (schema {SCHEMA_VERSION})")
        elif args.command == "list":
            print(
                json.dumps(
                    store.list_runs(**{key: getattr(args, key) for key in IDENTITY_FIELDS}),
                    indent=2,
                )
            )
        else:
            if not args.source.exists():
                raise ValueError("Import source does not exist")
            files = sorted(args.source.glob("*.jsonl")) if args.source.is_dir() else [args.source]
            if not files:
                raise ValueError("No JSONL files found")
            store.initialize()
            counts = {"inserted": 0, "updated": 0, "unchanged": 0, "failed": 0}
            for path in files:
                try:
                    if path.is_symlink() or path.suffix != ".jsonl":
                        raise ValueError("Only regular JSONL files are supported")
                    outcome = store.import_file(
                        path,
                        provider=args.provider,
                        **{key: getattr(args, key) for key in IDENTITY_FIELDS},
                    )
                    counts[outcome] += 1
                    print(f"{outcome}: {path.name}")
                except (ValueError, KeyError, TypeError, OSError, sqlite3.Error) as exc:
                    counts["failed"] += 1
                    print(f"failed: {path.name}: {exc}")
            print(json.dumps(counts))
            if counts["failed"]:
                raise SystemExit(1)
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.exit(1, f"Database error: {exc}\n")


if __name__ == "__main__":
    main()
