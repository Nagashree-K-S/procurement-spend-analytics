"""Load clean rows into PostgreSQL and build the star schema, all in one transaction."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal

import pandas as pd
import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from procurement.clean import CleanTable
from procurement.config import AS_OF_DATE, SQL_DIR
from procurement.generate import MONEY
from procurement.reasons import REJECT_REASONS

DATA_NOTE = "All data is generated. Findings are examples, not facts about a real company."


def _copy(conn: psycopg.Connection, table: str, columns: list[str], rows: Iterable[tuple]) -> None:
    statement = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(*table.split(".")), sql.SQL(", ").join(map(sql.Identifier, columns))
    )
    with conn.cursor() as cursor, cursor.copy(statement) as copy:
        for row in rows:
            copy.write_row(row)


def _python_values(column: pd.Series) -> list[object]:
    """Convert to types PostgreSQL understands: paise to exact rupees, missing to None."""
    if column.name in MONEY:
        return [None if pd.isna(v) else Decimal(int(v)).scaleb(-2) for v in column]
    if column.dtype.kind == "M":
        return [None if pd.isna(v) else v.date() for v in column]
    return [None if pd.isna(v) else v for v in column.astype(object)]


def _run_file(conn: psycopg.Connection, name: str) -> None:
    conn.execute((SQL_DIR / name).read_text(encoding="utf-8"))


def _staging_columns(conn: psycopg.Connection, table: str) -> list[str]:
    rows = conn.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'staging' AND table_name = %s ORDER BY ordinal_position",
        [table],
    )
    return [name for (name,) in rows]


def load(conn: psycopg.Connection, tables: dict[str, CleanTable]) -> None:
    """Replace everything in the database. On any error nothing changes."""
    with conn.transaction():
        _run_file(conn, "01_schemas.sql")
        _copy(
            conn,
            "audit.reject_reason",
            ["reason_code", "meaning", "what_to_do"],
            [(code, *text) for code, text in REJECT_REASONS.items()],
        )
        _copy(
            conn,
            "audit.file_summary",
            ["source_file", "rows_read", "rows_accepted", "rows_rejected", "rows_repaired",
             "rows_flagged"],
            [
                (f"{t.name}.csv", t.rows_read, len(t.accepted), len(t.rejected), t.rows_repaired,
                 t.warnings["source_row"].nunique())
                for t in tables.values()
            ],
        )  # fmt: skip
        for table in tables.values():
            columns = _staging_columns(conn, table.name)
            values = [_python_values(table.accepted[c]) for c in columns]
            _copy(conn, f"staging.{table.name}", columns, zip(*values, strict=True))

            rejected = table.rejected.astype(object).where(table.rejected.notna(), None)
            rejected["raw_row"] = rejected["raw_row"].map(Jsonb)
            _copy(conn, "audit.rejected_row", list(rejected), rejected.itertuples(index=False))
            flagged = table.warnings
            _copy(conn, "audit.flagged_row", list(flagged), flagged.itertuples(index=False))

        conn.execute(
            "INSERT INTO mart.report_info (as_of_date, data_note) VALUES (%s, %s)",
            [AS_OF_DATE, DATA_NOTE],
        )
        # Fresh statistics, so the planner does not guess at table sizes.
        conn.execute("ANALYZE")
        _run_file(conn, "02_build_star.sql")
        _run_file(conn, "03_reporting_views.sql")
        conn.execute("ANALYZE")
