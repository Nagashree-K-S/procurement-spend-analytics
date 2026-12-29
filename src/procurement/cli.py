"""Command line: generate, load, check, report, or run everything in order."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import psycopg

from procurement import reconcile
from procurement.clean import CleanTable, clean_all
from procurement.config import DEFAULT_SEED, RAW_DIR, REPORTS_DIR, TRUTH_DIR, DatabaseSettings
from procurement.generate import generate
from procurement.load import load
from procurement.report import write_reports


def _connect() -> psycopg.Connection:
    settings = DatabaseSettings.load()
    try:
        return psycopg.connect(**settings.connect_args(), connect_timeout=5)
    except psycopg.OperationalError as error:
        raise SystemExit(
            f"Cannot connect to PostgreSQL at {settings.host}:{settings.port}. "
            f"Is it running? Try scripts/db.ps1 start\n{error}"
        ) from error


def _generate(seed: int) -> None:
    counts = generate(seed, RAW_DIR, TRUTH_DIR)
    print(f"Generated {sum(counts.values()):,} rows in {len(counts)} files.")


def _clean() -> dict[str, CleanTable]:
    if not RAW_DIR.exists():
        raise SystemExit("No source files yet. Run: procurement generate")
    tables = clean_all(RAW_DIR)
    print(f"{'file':<22}{'read':>8}{'accepted':>10}{'rejected':>10}{'repaired':>10}")
    for t in tables.values():
        counts = (t.rows_read, len(t.accepted), len(t.rejected), t.rows_repaired)
        print(f"{t.name:<22}{counts[0]:>8,}{counts[1]:>10,}{counts[2]:>10,}{counts[3]:>10,}")
    return tables


def _report_differences(name: str, expected, actual) -> bool:
    differences = reconcile.compare(expected, actual)
    if differences.empty:
        print(f"{name}: all {len(expected)} totals match exactly.")
        return True
    print(f"{name}: {len(differences)} of {len(expected)} totals differ.")
    print(differences.to_string(index=False))
    return False


def _check_pandas(conn: psycopg.Connection, tables: dict[str, CleanTable]) -> bool:
    from_pandas = reconcile.pandas_totals(tables)
    from_sql = reconcile.sql_totals(conn)
    from_sql = from_sql[from_sql["metric"].isin(from_pandas["metric"].unique())]
    return _report_differences("SQL against pandas", from_sql, from_pandas)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="procurement", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="generate, load, check and report")
    gen = commands.add_parser("generate", help="write the source files")
    for command in (run, gen):
        command.add_argument("--seed", type=int, default=DEFAULT_SEED)
    commands.add_parser("load", help="clean the source files, load them and check the totals")
    commands.add_parser("report", help="write the findings and the rejected-rows workbook")
    check = commands.add_parser("check-powerbi", help="compare Power BI totals with SQL")
    check.add_argument("file", type=Path, help="saved result of powerbi/control_totals.dax")
    args = parser.parse_args(argv)

    if args.command in ("run", "generate"):
        _generate(args.seed)
    if args.command == "generate":
        return 0

    with _connect() as conn:
        if args.command in ("run", "load"):
            tables = _clean()
            load(conn, tables)
            print("Loaded into PostgreSQL.")
            if not _check_pandas(conn, tables):
                return 1
        if args.command in ("run", "report"):
            for path in write_reports(conn, REPORTS_DIR):
                print(f"Wrote {path}")
        if args.command == "check-powerbi":
            try:
                actual = reconcile.read_powerbi_export(args.file)
            except (OSError, ValueError) as error:
                raise SystemExit(str(error)) from error
            matched = _report_differences(
                "Power BI against SQL", reconcile.sql_totals(conn), actual
            )
            return 0 if matched else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
