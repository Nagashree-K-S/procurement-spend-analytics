"""Load small hand-made cases into a real PostgreSQL and check the business rules."""

from decimal import Decimal

import psycopg
import pytest

from procurement import reconcile
from procurement.clean import clean_all
from procurement.load import load

pytestmark = pytest.mark.db


def order(number: int, day="2024-05-01", vendor="V1", tender="", status="Issued") -> str:
    return f"PO{number},{day},{vendor},D1,{tender},{status}"


def line(number: int, quantity=10, price="100.00", due="2024-05-20", item="I1") -> str:
    return f"PO{number},1,,{item},{quantity},{price},{due}"


def receipt(number: int, po: int, day: str, received=10, rejected=0) -> str:
    return f"G{number},PO{po},1,{day},{received},{rejected}"


def bill(number: int, po: int, day: str, quantity: int, price="100.00") -> str:
    return f"N{number},V1,PO{po},1,{day},{quantity},{price},{quantity * float(price):.2f},0.00"


def test_delivery_status(load_sources):
    conn = load_sources(
        purchase_orders=[*(order(n) for n in range(1, 9)), order(9, status="Cancelled")],
        purchase_order_lines=[*(line(n) for n in range(1, 8)), line(8, due="2026-04-10"), line(9)],
        deliveries=[
            receipt(1, 1, "2024-05-20"),  # on the promised day
            receipt(2, 2, "2024-05-23"),  # three days late
            receipt(3, 3, "2024-05-10", 6),  # two parts, the last one late
            receipt(4, 3, "2024-05-25", 4),
            receipt(5, 4, "2024-05-10", 6),  # the rest never came
            receipt(6, 5, ""),  # arrived, but the record is unusable
            receipt(7, 6, "2024-05-19"),  # complete, and a repeated record changes nothing
            receipt(7, 6, "2024-05-19"),
        ],
    )
    rows = conn.execute(
        "SELECT po_number, delivery_status, days_late FROM mart.fact_order_line ORDER BY po_number"
    ).fetchall()
    assert rows == [
        ("PO1", "On time", None),
        ("PO2", "Late", 3),
        ("PO3", "Late", 5),
        ("PO4", "Overdue", 680),  # 20 May 2024 to 31 March 2026
        ("PO5", "Unknown", None),
        ("PO6", "On time", None),
        ("PO7", "Overdue", 680),
        ("PO8", "Not due", None),
        ("PO9", "Cancelled", None),
    ]


def test_benchmark_is_the_median_of_the_same_item_and_quarter(load_sources):
    conn = load_sources(
        purchase_orders=[
            order(1), order(2), order(3), order(4),
            order(5, day="2024-08-01"),  # next quarter, on its own
            order(6, status="Cancelled"),
        ],
        purchase_order_lines=[
            line(1, price="90.00"), line(2, price="100.00"),
            line(3, price="110.00"), line(4, price="130.00"),
            line(5, price="200.00", due="2024-08-20"),
            line(6, price="60.00"),  # cancelled, so it must not lower the benchmark
        ],
    )  # fmt: skip
    rows = conn.execute(
        "SELECT benchmark_price, paid_above_benchmark FROM mart.fact_order_line ORDER BY po_number"
    ).fetchall()
    assert rows == [
        (Decimal("100.00"), Decimal("0")),
        (Decimal("100.00"), Decimal("0")),
        (Decimal("100.00"), Decimal("100.00")),
        (Decimal("100.00"), Decimal("300.00")),
        (Decimal("200.00"), Decimal("0")),
        (None, Decimal("0")),
    ]


def test_overbilling(load_sources):
    conn = load_sources(
        purchase_orders=[order(1), order(2), order(3)],
        purchase_order_lines=[line(1), line(2), line(3)],
        deliveries=[
            receipt(1, 1, "2024-05-10", 10, 2),  # 8 accepted
            receipt(2, 2, "2024-05-10"),
            receipt(3, 3, ""),  # unusable, so nothing can be said about quantity
        ],
        invoices=[
            bill(1, 1, "2024-05-12", 8),
            bill(2, 1, "2024-06-12", 8),  # the same goods billed again
            bill(3, 2, "2024-05-12", 10, "105.00"),
            bill(4, 3, "2024-05-12", 10),
        ],
    )
    rows = conn.execute(
        "SELECT price_overbilled_amount, quantity_overbilled_amount "
        "FROM mart.fact_invoice ORDER BY invoice_number"
    ).fetchall()
    assert rows == [(0, 0), (0, 800), (50, 0), (0, 0)]


def test_tender_stages(load_sources):
    tender = "Electrical,D1,2024-04-01,2024-04-11,2024-05-01"
    conn = load_sources(
        tenders=[
            f"T1,{tender},2024-05-16,V1,1000.00,Awarded",
            f"T2,{tender},,,1000.00,Cancelled",
            f"T3,{tender},2024-05-16,V1,1000.00,Awarded",  # no order yet
        ],
        tender_bids=[
            "B1,T1,V1,2024-04-30,900.00,Y",
            "B2,T1,V2,2024-04-30,,Y",  # amount unreadable, but still a bid
        ],
        purchase_orders=[order(1, day="2024-05-21", tender="T1")],
        purchase_order_lines=[line(1, due="2024-06-20")],
    )
    rows = conn.execute(
        "SELECT tender_number, is_completed, preparation_days, bidding_days, evaluation_days, "
        "       ordering_days, cycle_days, bids_received, awarded_amount "
        "FROM mart.fact_tender ORDER BY tender_number"
    ).fetchall()
    assert rows[0] == ("T1", True, 10, 20, 15, 5, 50, 2, Decimal("900.00"))
    assert rows[1] == ("T2", False, None, None, None, None, None, 0, None)
    assert rows[2] == ("T3", False, None, None, None, None, None, 0, None)


def test_order_keeps_its_route_when_the_tender_was_rejected(load_sources):
    conn = load_sources(
        tenders=["T1,Electrical,D1,2024-04-01,,2024-05-01,2024-05-16,V1,1000.00,Awarded"],
        purchase_orders=[order(1, day="2024-05-21", tender="T1")],
        purchase_order_lines=[line(1, due="2024-06-20")],
    )
    row = conn.execute("SELECT buying_route, tender_number FROM mart.fact_order_line").fetchone()
    assert row == ("Tender", None)


def test_dates_use_the_indian_fiscal_year(load_sources):
    conn = load_sources()
    rows = conn.execute(
        "SELECT fiscal_year, fiscal_quarter, fiscal_month_number FROM mart.dim_date "
        "WHERE date_key IN ('2024-04-01', '2025-03-31', '2026-01-01') ORDER BY date_key"
    ).fetchall()
    assert rows == [
        ("FY2024-25", "FY2024-25 Q1", 1),
        ("FY2024-25", "FY2024-25 Q4", 12),
        ("FY2025-26", "FY2025-26 Q4", 10),
    ]


def test_a_failed_load_changes_nothing(load_sources, test_database, tmp_path):
    load_sources(purchase_orders=[order(1)], purchase_order_lines=[line(1)]).commit()
    tables = clean_all(tmp_path / "raw")
    tables["purchase_order_lines"].accepted["quantity"] = 0  # breaks a database rule
    with psycopg.connect(**test_database.connect_args()) as conn:
        with pytest.raises(psycopg.errors.CheckViolation):
            load(conn, tables)
        assert conn.execute("SELECT count(*) FROM mart.fact_order_line").fetchone() == (1,)


def test_generated_data_reconciles(generated, test_database):
    """The full data set: star schema totals against totals worked out in pandas."""
    tables = clean_all(generated[0])
    with psycopg.connect(**test_database.connect_args()) as conn:
        load(conn, tables)
        from_sql = reconcile.sql_totals(conn)
        reasons = conn.execute(
            "SELECT count(*), count(r.reason_code) FROM audit.rejected_row AS r"
        ).fetchone()
    from_pandas = reconcile.pandas_totals(tables)
    checked = from_sql[from_sql["metric"].isin(from_pandas["metric"].unique())]
    assert len(checked) == len(from_pandas) == 55
    assert reconcile.compare(checked, from_pandas).empty
    assert reasons[0] == reasons[1] > 1000
