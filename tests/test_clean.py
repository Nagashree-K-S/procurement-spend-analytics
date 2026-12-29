import pandas as pd
import pytest

from conftest import write_sources
from procurement.clean import clean_all, parse_dates, parse_numbers

ORDER = "PO1,2024-05-01,V1,D1,,Issued"
LINE = "PO1,1,,I1,10,100.00,2024-05-20"


def reasons(table) -> dict[int, str]:
    return dict(zip(table.rejected["source_row"], table.rejected["reason_code"], strict=True))


@pytest.mark.parametrize(
    ("text", "paise"),
    [
        ("202.80", 20280),
        ("₹1,20,500.00", 12050000),
        ("Rs. 75", 7500),
        ("0.1", 10),
        ("-5", -500),
        ("1.234", None),  # a third decimal cannot be a rupee amount
        ("12 boxes", None),
        ("1e5", None),
    ],
)
def test_money_is_read_exactly(text, paise):
    value = parse_numbers(pd.Series([text]), 100)[0]
    assert pd.isna(value) if paise is None else value == paise


def test_whole_numbers_may_not_have_a_fraction():
    values = parse_numbers(pd.Series(["33", "33.0", "33.5"]), 1)
    assert values[:2].tolist() == [33, 33]
    assert pd.isna(values[2])


def test_dates_are_day_first_and_must_exist():
    dates = parse_dates(pd.Series(["2024-05-04", "04/05/2024", "04-May-2024", "31/02/2025", "x"]))
    assert (dates[:3] == pd.Timestamp("2024-05-04")).all()
    assert dates[3:].isna().all()


def test_repeat_and_reused_numbers_get_different_reasons(tmp_path):
    raw = write_sources(
        tmp_path, purchase_orders=[ORDER, ORDER, ORDER.replace("V1", "V2"), ORDER.replace("V1", "")]
    )
    orders = clean_all(raw)["purchase_orders"]
    assert orders.accepted["source_row"].tolist() == [1]
    assert reasons(orders) == {2: "DUPLICATE_ROW", 3: "DUPLICATE_KEY", 4: "MISSING_VALUE"}


def test_a_bad_first_copy_does_not_push_out_a_good_one(tmp_path):
    raw = write_sources(tmp_path, purchase_orders=[ORDER.replace("V1", ""), ORDER])
    orders = clean_all(raw)["purchase_orders"]
    assert orders.accepted["source_row"].tolist() == [2]


def test_rows_follow_their_rejected_parent(tmp_path):
    raw = write_sources(
        tmp_path,
        purchase_orders=[ORDER.replace("V1", "V9")],
        purchase_order_lines=[LINE, LINE.replace("PO1", "PO7")],
        deliveries=["G1,PO1,1,2024-05-10,10,0"],
    )
    tables = clean_all(raw)
    assert reasons(tables["purchase_orders"]) == {1: "UNKNOWN_VENDOR"}
    assert reasons(tables["purchase_order_lines"]) == {1: "PARENT_REJECTED", 2: "UNKNOWN_ORDER"}
    assert reasons(tables["deliveries"]) == {1: "PARENT_REJECTED"}


def test_unknown_department_is_kept_and_flagged(tmp_path):
    raw = write_sources(tmp_path, purchase_orders=[ORDER.replace("D1", "")])
    orders = clean_all(raw)["purchase_orders"]
    assert len(orders.accepted) == 1
    assert orders.warnings["warning_code"].tolist() == ["UNKNOWN_DEPARTMENT"]


def test_all_problems_of_a_row_are_listed(tmp_path):
    raw = write_sources(
        tmp_path, purchase_orders=[ORDER], purchase_order_lines=["PO1,1,,I9,,100.00,2024-05-20"]
    )
    rejected = clean_all(raw)["purchase_order_lines"].rejected.iloc[0]
    assert rejected["reason_code"] == "MISSING_VALUE"
    assert "quantity is blank" in rejected["reason_detail"]
    assert "I9" in rejected["reason_detail"]


@pytest.mark.parametrize(
    ("price", "reason"),
    [("20.00", None), ("19.99", "PRICE_OUT_OF_RANGE"), ("500.00", None),
     ("500.01", "PRICE_OUT_OF_RANGE"), ("0", "NOT_POSITIVE")],
)  # fmt: skip
def test_price_limits(tmp_path, price, reason):
    raw = write_sources(
        tmp_path, purchase_orders=[ORDER], purchase_order_lines=[LINE.replace("100.00", price)]
    )
    assert reasons(clean_all(raw)["purchase_order_lines"]).get(1) == reason


def test_a_missing_column_is_named(tmp_path):
    raw = write_sources(tmp_path)
    (raw / "vendors.csv").write_text("vendor_code\nV1\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"vendors\.csv is missing columns: vendor_name"):
        clean_all(raw)
