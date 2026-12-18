"""Command line interface: python -m fdw <command>."""
from __future__ import annotations

import argparse
import sys
from contextlib import closing
from pathlib import Path

from . import benchmark
from .db import connect, init_schema, list_queries, load_query
from .importer import (DuplicateFlightError, FlightImportError, ImportResult, import_directory,
                       import_flight)
from .reporting import format_table

DEFAULT_DB = "flights.db"


def _print_result(result: ImportResult) -> None:
    note = f", {result.skipped_lines} damaged line(s) skipped" if result.skipped_lines else ""
    print(f"Imported flight {result.flight_id} ({result.label or 'no label'}): "
          f"{result.samples} samples, {result.alarms} alarm events{note}")


def _run_query(conn, sql: str) -> None:
    cursor = conn.execute(sql)
    columns = [d[0] for d in cursor.description]
    rows = [tuple(r) for r in cursor.fetchall()]
    print(format_table(columns, rows))


def cmd_init(args) -> int:
    with closing(connect(args.db)) as conn:       # closing(): always release the file (Windows locks open files)
        init_schema(conn)
    print(f"Database ready: {args.db}")
    return 0


def cmd_import(args) -> int:
    with closing(connect(args.db)) as conn:
        init_schema(conn)
        try:
            _print_result(import_flight(conn, args.telemetry, args.alarms, args.label))
        except DuplicateFlightError as error:
            print(f"Skipped: {error}")
            return 0
        except (FlightImportError, OSError) as error:
            print(f"Error: {error}", file=sys.stderr)
            return 1
    return 0


def cmd_import_all(args) -> int:
    with closing(connect(args.db)) as conn:
        init_schema(conn)
        results, messages = import_directory(conn, args.directory)
    for result in results:
        _print_result(result)
    for message in messages:
        print(message)
    if not results and not messages:
        print(f"No *_telemetry.csv files found in {args.directory}")
    return 0


def _database_missing(path) -> bool:
    if Path(path).exists():
        return False
    print(f"Database {path} does not exist. Run: python -m fdw import-all data", file=sys.stderr)
    return True


def cmd_list(args) -> int:
    if _database_missing(args.db):
        return 1
    with closing(connect(args.db, read_only=True)) as conn:
        _run_query(conn, load_query("q01_overview"))
    return 0


def cmd_query(args) -> int:
    if _database_missing(args.db):
        return 1
    with closing(connect(args.db, read_only=True)) as conn:   # read-only: a query can never change the data
        try:
            if args.file:
                sql = Path(args.file).read_text(encoding="utf-8")
            elif args.name:
                sql = load_query(args.name)
            else:
                print("Available queries:\n  " + "\n  ".join(list_queries()))
                return 0
            _run_query(conn, sql)
        except (FileNotFoundError, OSError) as error:
            print(f"Error: {error}", file=sys.stderr)
            return 1
        except Exception as error:   # SQL mistakes in the user's own file
            print(f"SQL error: {error}", file=sys.stderr)
            return 1
    return 0


def cmd_benchmark(args) -> int:
    result = benchmark.run(flights=args.flights, samples_per_flight=args.samples, repeats=args.repeats)
    print(f"{result['rows']:,} telemetry rows, query repeated {result['repeats']} times\n")
    for key, title in (("with_index", "WITH index"), ("without_index", "WITHOUT index")):
        print(f"{title}:\n  plan: {result[key]['plan']}\n  time: {result[key]['seconds']:.3f} s\n")
    faster = result["without_index"]["seconds"] / max(result["with_index"]["seconds"], 1e-9)
    print(f"The index makes this query about {faster:.0f}x faster.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="fdw", description="Flight data warehouse (SQLite)")
    sub = parser.add_subparsers(dest="command", required=True)

    def add(name, func, help_text):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--db", default=DEFAULT_DB, help="database file (default: %(default)s)")
        p.set_defaults(func=func)
        return p

    add("init", cmd_init, "create the database tables and views")

    p = add("import", cmd_import, "import one flight (telemetry CSV, optional alarms CSV)")
    p.add_argument("telemetry")
    p.add_argument("--alarms")
    p.add_argument("--label")

    p = add("import-all", cmd_import_all, "import every *_telemetry.csv in a folder")
    p.add_argument("directory")

    add("list", cmd_list, "show an overview of all flights")

    p = add("query", cmd_query, "run a saved query (no name = list them) or your own SQL file")
    p.add_argument("name", nargs="?")
    p.add_argument("--file", help="run the SQL in this file instead")

    p = sub.add_parser("benchmark", help="compare a query with and without an index")
    p.add_argument("--flights", type=int, default=40)
    p.add_argument("--samples", type=int, default=5000)
    p.add_argument("--repeats", type=int, default=200)
    p.set_defaults(func=cmd_benchmark)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
