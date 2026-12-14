import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agent300.comparison import compare_run
from agent300.demo import main, prepare_demo
from agent300.viewer import main as viewer_main


class DemoTests(unittest.TestCase):
    def test_prepare_is_offline_idempotent_and_preserves_existing_runs(self):
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "demo.sqlite3"
            with patch.dict(os.environ, {}, clear=True):
                store, ids = prepare_demo(database)
                _, repeated = prepare_demo(database)
            self.assertEqual(ids, repeated)
            self.assertEqual(len(store.list_runs()["runs"]), 2)
            errors = []
            for run_id in ids:
                report = compare_run(store, run_id)
                self.assertEqual(report["baseline_count"], 2)
                metric = next(m for m in report["metrics"] if m["key"] == "call_errors")
                self.assertEqual(metric["baseline_mean"], 0.5)
                errors.append(metric["selected"])
                self.assertIsNone(store.get_run(run_id)["run"]["content"])
            self.assertEqual(sorted(errors), [0, 1])

    def test_prepare_only_does_not_start_server(self):
        with tempfile.TemporaryDirectory() as folder, patch("agent300.demo.serve") as serve:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    main(["--prepare-only", "--db", str(Path(folder) / "demo.sqlite3")]), 0
                )
            serve.assert_not_called()

    def test_invalid_configuration_has_a_short_cli_error(self):
        for entry, args in ((main, ["--port", "-1"]), (viewer_main, ["--db", "missing.sqlite3"])):
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit):
                entry(args)
            self.assertNotIn("Traceback", stderr.getvalue())
            self.assertTrue(stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
