"""Prove that totals agree: SQL against pandas, and SQL against Power BI."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd
import psycopg

from procurement.clean import CleanTable

KEYS = ["metric", "slice", "member"]


def sql_totals(conn: psycopg.Connection) -> pd.DataFrame:
    rows = conn.execute("SELECT metric, slice, member, value FROM reporting.v_control_totals")
    return pd.DataFrame(rows.fetchall(), columns=[*KEYS, "value"])


def pandas_totals(tables: dict[str, CleanTable]) -> pd.DataFrame:
    """Work out money and row totals straight from the clean rows, without using the star schema.

    A join that repeats or loses rows in SQL shows up here as a difference.
    """
    orders = tables["purchase_orders"].accepted[["po_number", "po_date", "status"]]
    items = tables["items"].accepted[["item_code", "category"]]
    lines = tables["purchase_order_lines"].accepted.drop(columns="po_date").merge(orders)
    lines = lines.merge(items)
    lines["Spend"] = lines["quantity"] * lines["unit_price"]
    lines["Order Lines"] = 100  # paise, like the amounts

    bills = tables["invoices"].accepted.merge(
        lines[["po_number", "line_number", "category", "unit_price"]]
    )
    bills["Invoiced Amount"] = bills["amount"]
    extra = (bills["unit_price_billed"] - bills["unit_price"]).clip(lower=0)
    bills["Price Overbilled"] = extra * bills["quantity_billed"]

    tenders = tables["tenders"].accepted.copy()
    tenders["Tenders"] = 100

    parts = []
    for frame, day, metrics in (
        (lines[lines["status"] != "Cancelled"], "po_date", ["Spend", "Order Lines"]),
        (bills, "invoice_date", ["Invoiced Amount", "Price Overbilled"]),
        (tenders, "published_date", ["Tenders"]),
    ):
        first_year = frame[day].dt.year - (frame[day].dt.month < 4)
        label = "FY" + first_year.astype(str) + "-" + (first_year + 1).astype(str).str[-2:]
        for metric in metrics:
            for slice_name, member in (
                ("Total", pd.Series("All", index=frame.index)),
                ("Fiscal year", label),
                ("Category", frame["category"]),
            ):
                sums = frame[metric].groupby(member).sum()
                parts.append(
                    pd.DataFrame(
                        {
                            "metric": metric,
                            "slice": slice_name,
                            "member": sums.index,
                            "value": [Decimal(int(v)).scaleb(-2) for v in sums],
                        }
                    )
                )
    return pd.concat(parts, ignore_index=True)


def read_powerbi_export(path: Path) -> pd.DataFrame:
    """Read the result of powerbi/control_totals.dax, saved as CSV or pasted into a text file."""
    text = path.read_text(encoding="utf-8-sig")
    frame = pd.read_csv(
        path, sep="\t" if "\t" in text.splitlines()[0] else ",", dtype=str,
        keep_default_na=False, encoding="utf-8-sig",
    )  # fmt: skip
    # DAX names its columns [Metric]; exports may add a table name in front.
    frame.columns = [c.split("[")[-1].strip("] ") for c in frame.columns]
    missing = {"slice", "member"} - set(frame.columns)
    if missing:
        raise ValueError(f"{path.name} has no column named {', '.join(sorted(missing))}")
    frame = frame.melt(id_vars=["slice", "member"], var_name="metric")
    try:
        frame["value"] = [Decimal(v.replace(",", "").strip() or "0") for v in frame["value"]]
    except InvalidOperation as error:
        raise ValueError(f"{path.name} has a value that is not a number") from error
    return frame[[*KEYS, "value"]]


def compare(expected: pd.DataFrame, actual: pd.DataFrame) -> pd.DataFrame:
    """Return one row per difference. No tolerance: a paisa off is a difference."""
    both = expected.merge(actual, on=KEYS, how="outer", suffixes=("_expected", "_actual"))
    # A zero total may simply be left out by either side.
    left = both["value_expected"].map(lambda v: Decimal(0) if pd.isna(v) else v)
    right = both["value_actual"].map(lambda v: Decimal(0) if pd.isna(v) else v)
    return both[[a != b for a, b in zip(left, right, strict=True)]]
