"""Read-only localhost run viewer. No agent imports or model requests."""

import argparse
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from agent300.analysis import analyze_run, validate_policies
from agent300.comparison import compare_run
from agent300.database import SQLiteRunStore
from agent300.groundedness import EvaluationStore, public_report
from agent300.review import review_summary
from agent300.run_store import FileRunStore, RunStore

ASSETS = Path(__file__).parent / "web"


def browser_json(value):
    """Use decimal strings for nanosecond timestamps, beyond JS Number precision."""
    if isinstance(value, dict):
        return {
            k: str(v) if k.endswith("_unix_nano") and v is not None else browser_json(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [browser_json(v) for v in value]
    return value


def make_handler(store: RunStore, *, analysis_policies=None, evaluations=None):
    evaluation_store = evaluations or EvaluationStore()
    validate_policies(analysis_policies)

    class Handler(BaseHTTPRequestHandler):
        def send_body(self, status, body, content_type):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)

        def send_json(self, status, value):
            self.send_body(
                status,
                json.dumps(browser_json(value), ensure_ascii=False).encode(),
                "application/json; charset=utf-8",
            )

        def do_GET(self):
            parsed = urlparse(self.path)
            try:
                if parsed.path == "/api/runs":
                    listing = store.list_runs()
                    if parse_qs(parsed.query).get("review") == ["1"]:
                        for summary in listing["runs"]:
                            try:
                                summary["review"] = review_summary(
                                    store.get_run(summary["id"], include_content=True),
                                    policies=analysis_policies,
                                )
                            except (ValueError, KeyError, TypeError, OSError, sqlite3.Error):
                                summary["review"] = {"state": "unavailable", "needs_review": False}
                    return self.send_json(200, listing)
                if parsed.path.startswith("/api/runs/"):
                    run_id = parsed.path.removeprefix("/api/runs/")
                    if run_id.endswith("/comparison"):
                        return self.send_json(
                            200,
                            compare_run(
                                store,
                                run_id.removesuffix("/comparison"),
                                evaluations=evaluation_store,
                            ),
                        )
                    if run_id.endswith("/groundedness"):
                        run_id = run_id.removesuffix("/groundedness")
                        document = store.get_run(run_id, include_content=True)
                        report = evaluation_store.latest(document)
                        if report is None:
                            return self.send_json(200, {"status": "not_evaluated"})
                        show_content = parse_qs(parsed.query).get("content") == ["1"]
                        return self.send_json(
                            200, report if show_content else public_report(report)
                        )
                    is_analysis = run_id.endswith("/analysis")
                    if is_analysis:
                        run_id = run_id.removesuffix("/analysis")
                    content = parse_qs(parsed.query).get("content") == ["1"]
                    # Saved data can be analyzed without returning raw text to the browser.
                    # metadata_only is the deliberate lower-coverage analysis option.
                    analyze_saved = is_analysis and parse_qs(parsed.query).get("metadata_only") != [
                        "1"
                    ]
                    document = store.get_run(
                        run_id, include_content=analyze_saved or (content and not is_analysis)
                    )
                    return self.send_json(
                        200,
                        analyze_run(document, policies=analysis_policies)
                        if is_analysis
                        else document,
                    )
                assets = {
                    "/": ("index.html", "text/html"),
                    "/app.js": ("app.js", "text/javascript"),
                    "/style.css": ("style.css", "text/css"),
                    "/navigation.js": ("navigation.js", "text/javascript"),
                    "/review_display.js": ("review_display.js", "text/javascript"),
                }
                if parsed.path in assets:
                    filename, mime = assets[parsed.path]
                    return self.send_body(
                        200, (ASSETS / filename).read_bytes(), mime + "; charset=utf-8"
                    )
                self.send_json(404, {"error": "Not found"})
            except KeyError:
                self.send_json(404, {"error": "Run not found"})
            except (ValueError, TypeError, OSError, sqlite3.Error) as exc:
                self.send_json(
                    422,
                    {
                        "error": f"Unable to read saved run ({type(exc).__name__}). Refresh or check the source file."
                    },
                )

        def log_message(self, format, *args):
            pass

    return Handler


def serve(store, *, port=8765, analysis_policies=None, evaluations=None):
    """Serve local saved data only. Always close the socket when interrupted."""
    handler = make_handler(store, analysis_policies=analysis_policies, evaluations=evaluations)
    with ThreadingHTTPServer(("127.0.0.1", port), handler) as server:
        print(f"Agent300 viewer: http://127.0.0.1:{server.server_port}", flush=True)
        print("Read-only local traces. No API calls. Press Ctrl+C to stop.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    storage = parser.add_mutually_exclusive_group()
    storage.add_argument(
        "--db", type=Path, help="Read an imported SQLite database instead of files"
    )
    storage.add_argument(
        "--traces", type=Path, default=Path(__file__).resolve().parents[1] / "traces"
    )
    parser.add_argument("--provider", help="Known provider passed to normalization, e.g. openai")
    parser.add_argument(
        "--analysis-policies", type=Path, help="Optional JSON tool repetition policies"
    )
    parser.add_argument(
        "--evaluations", type=Path, help="Directory of saved groundedness evaluations"
    )
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    if args.db and args.provider:
        parser.error(
            "--provider applies to file storage/import; SQLite already stores provider metadata"
        )
    try:
        policies = (
            json.loads(args.analysis_policies.read_text()) if args.analysis_policies else None
        )
        validate_policies(policies)
        if args.db:
            store = SQLiteRunStore(args.db)
            store.check()
        else:
            store = FileRunStore(args.traces, provider=args.provider)
            store._files()
        serve(
            store,
            port=args.port,
            analysis_policies=policies,
            evaluations=EvaluationStore(args.evaluations) if args.evaluations else None,
        )
    except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
        parser.exit(1, f"Could not start viewer: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
