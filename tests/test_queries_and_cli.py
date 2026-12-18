import contextlib
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from helpers import ROOT, new_db
from fdw import benchmark, cli
from fdw.db import list_queries, load_query
from fdw.importer import import_directory


def run_cli(*argv):
    """Run a CLI command and check that it left no database connection open.

    An open connection keeps the file locked on Windows, so it could not be deleted afterwards.
    """
    opened = []
    real_connect = sqlite3.connect

    def tracking_connect(*args, **kwargs):
        connection = real_connect(*args, **kwargs)
        opened.append(connection)
        return connection

    out, err = io.StringIO(), io.StringIO()
    with mock.patch.object(sqlite3, "connect", tracking_connect):
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(list(argv))
    for connection in opened:
        try:
            connection.execute("SELECT 1")
        except sqlite3.ProgrammingError:
            continue                                   # closed, as it should be
        connection.close()
        raise AssertionError(f"'{argv[0]}' left a database connection open")
    return code, out.getvalue(), err.getvalue()


class SavedQueryTests(unittest.TestCase):
    def setUp(self):
        self.conn = new_db()
        self.addCleanup(self.conn.close)
        import_directory(self.conn, ROOT / "data")

    def test_there_are_saved_queries(self):
        self.assertGreaterEqual(len(list_queries()), 5)

    def test_every_saved_query_runs_and_returns_rows(self):
        for name in list_queries():
            with self.subTest(query=name):
                rows = self.conn.execute(load_query(name)).fetchall()
                self.assertGreater(len(rows), 0)

    def test_overview_has_one_row_per_flight(self):
        rows = self.conn.execute(load_query("q01_overview")).fetchall()
        self.assertEqual(len(rows), 5)

    def test_link_quality_is_sorted_worst_first(self):
        rows = self.conn.execute(load_query("q02_link_quality")).fetchall()
        losses = [r["loss_pct"] for r in rows]
        self.assertEqual(losses, sorted(losses, reverse=True))
        self.assertEqual(rows[0]["label"], "lossy_link")

    def test_alarm_timeline_shows_how_long_an_alarm_lasted(self):
        rows = self.conn.execute(load_query("q05_alarm_timeline")).fetchall()
        self.assertTrue(any(r["lasted_s"] is not None for r in rows))
        self.assertTrue(all(r["raised_at_s"] is not None for r in rows))

    def test_unknown_query_name_is_reported(self):
        with self.assertRaises(FileNotFoundError):
            load_query("does_not_exist")


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = str(Path(self.tmp.name) / "test.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_full_workflow(self):
        code, out, _ = run_cli("init", "--db", self.db)
        self.assertEqual(code, 0)
        code, out, _ = run_cli("import-all", str(ROOT / "data"), "--db", self.db)
        self.assertEqual(code, 0)
        self.assertIn("Imported flight", out)
        code, out, _ = run_cli("list", "--db", self.db)
        self.assertEqual(code, 0)
        self.assertIn("lossy_link", out)
        self.assertIn("(5 rows)", out)
        code, out, _ = run_cli("query", "q04_limit_violations", "--db", self.db)
        self.assertEqual(code, 0)
        self.assertIn("altitude_above", out)

    def test_query_without_name_lists_the_saved_queries(self):
        run_cli("import-all", str(ROOT / "data"), "--db", self.db)
        code, out, _ = run_cli("query", "--db", self.db)
        self.assertEqual(code, 0)
        self.assertIn("q01_overview", out)

    def test_query_on_missing_database_is_an_error(self):
        code, _, err = run_cli("query", "q01_overview", "--db", self.db)
        self.assertEqual(code, 1)
        self.assertIn("does not exist", err)
        code, _, err = run_cli("list", "--db", self.db)           # "list" must give the same clear message
        self.assertEqual(code, 1)
        self.assertIn("does not exist", err)

    def test_own_sql_file_and_sql_mistakes(self):
        run_cli("import-all", str(ROOT / "data"), "--db", self.db)
        good = Path(self.tmp.name) / "mine.sql"
        good.write_text("SELECT COUNT(*) AS n FROM telemetry", encoding="utf-8")
        code, out, _ = run_cli("query", "--file", str(good), "--db", self.db)
        self.assertEqual(code, 0)
        self.assertIn("n", out)
        bad = Path(self.tmp.name) / "bad.sql"
        bad.write_text("SELEKT nothing", encoding="utf-8")
        code, _, err = run_cli("query", "--file", str(bad), "--db", self.db)
        self.assertEqual(code, 1)
        self.assertIn("SQL error", err)

    def test_queries_cannot_change_the_data(self):
        run_cli("import-all", str(ROOT / "data"), "--db", self.db)
        destructive = Path(self.tmp.name) / "drop.sql"
        destructive.write_text("DELETE FROM telemetry", encoding="utf-8")
        code, _, err = run_cli("query", "--file", str(destructive), "--db", self.db)
        self.assertEqual(code, 1)
        _, out, _ = run_cli("list", "--db", self.db)
        self.assertIn("(5 rows)", out)

    def test_importing_the_same_file_again_is_skipped(self):
        telemetry = str(ROOT / "data" / "normal_telemetry.csv")
        run_cli("import", telemetry, "--db", self.db)
        code, out, _ = run_cli("import", telemetry, "--db", self.db)
        self.assertEqual(code, 0)
        self.assertIn("already imported", out)


class BenchmarkTests(unittest.TestCase):
    def test_index_is_used_and_dropping_it_causes_a_full_scan(self):
        result = benchmark.run(flights=4, samples_per_flight=300, repeats=3)
        self.assertIn("idx_telemetry_flight_ts", result["with_index"]["plan"])
        self.assertIn("SCAN", result["without_index"]["plan"])
        self.assertNotIn("idx_telemetry_flight_ts", result["without_index"]["plan"])


if __name__ == "__main__":
    unittest.main()
