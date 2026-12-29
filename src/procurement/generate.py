"""Write the source files: simulated purchasing plus the kind of errors real exports contain.

Every injected error is written to data/truth/injected_errors.csv with the outcome we expect from
cleaning. The pipeline never reads that file. Only the tests do.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from procurement.simulate import simulate

MONEY = {
    "standard_price",
    "estimated_value",
    "bid_amount",
    "unit_price",
    "unit_price_billed",
    "amount",
    "gst_amount",
}
KEPT = "KEPT_WITH_WARNING"
Change = Callable[[pd.Series], dict[str, str]]


def _to_text(frame: pd.DataFrame) -> pd.DataFrame:
    """Render every value the way a clean export would show it."""
    text = pd.DataFrame(index=frame.index)
    for column in frame:
        values = frame[column]
        if column in MONEY:
            text[column] = [f"{v // 100}.{v % 100:02d}" for v in values]
        else:
            text[column] = ["" if pd.isna(v) else str(v) for v in values]
    return text


def _indian_format(amount: str) -> str:
    """120500.00 -> Rs. 1,20,500.00 with a rupee sign."""
    whole, _, paise = amount.partition(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return f"₹{','.join([*groups, tail])}.{paise}"


class ErrorInjector:
    """Changes one source table at a time. Each row gets at most one error."""

    def __init__(self, name: str, frame: pd.DataFrame, rng: np.random.Generator):
        self.name = name
        self.rng = rng
        self.frame = _to_text(frame)
        self.frame["_order"] = np.arange(len(frame), dtype=float)
        self.frame["_error"] = ""
        self.frame["_expected"] = ""

    def _pick(self, count: int, where: pd.Series | None = None) -> np.ndarray:
        free = self.frame["_error"] == ""
        if where is not None:
            free &= where
        return self.rng.choice(self.frame.index[free], count, replace=False)

    def restyle(self, column: str, share: float, change: Callable[[str], str]) -> None:
        """Harmless format differences that cleaning should repair."""
        filled = self.frame.index[self.frame[column] != ""]
        rows = self.rng.choice(filled, round(len(filled) * share), replace=False)
        self.frame.loc[rows, column] = self.frame.loc[rows, column].map(change)

    def restyle_dates(self, *columns: str) -> None:
        for column in columns:
            self.restyle(column, 0.12, lambda v: pd.Timestamp(v).strftime("%d/%m/%Y"))
            # Only rows still in ISO form, so that no date is changed twice.
            iso = self.frame[column].str.match(r"\d{4}-")
            rows = self.rng.choice(self.frame.index[iso], round(iso.sum() * 0.05), replace=False)
            self.frame.loc[rows, column] = [
                pd.Timestamp(v).strftime("%d-%b-%Y") for v in self.frame.loc[rows, column]
            ]

    def corrupt(
        self, error: str, expected: str, count: int, change: Change, where: pd.Series | None = None
    ) -> None:
        for row in self._pick(count, where):
            for column, value in change(self.frame.loc[row]).items():
                self.frame.loc[row, column] = value
            self.frame.loc[row, ["_error", "_expected"]] = [error, expected]

    def add_copies(self, error: str, expected: str, count: int, change: Change | None = None):
        """Add extra rows further down the file, exact copies unless `change` alters them."""
        rows = self._pick(count)
        copies = self.frame.loc[rows].copy()
        # The original must stay valid, so that exactly one of the pair is rejected.
        self.frame.loc[rows, "_error"] = "original"
        copies["_order"] += self.rng.uniform(0.5, 400, count)
        copies["_error"], copies["_expected"] = error, expected
        if change:
            for row in copies.index:
                for column, value in change(copies.loc[row]).items():
                    copies.loc[row, column] = value
        self.frame = pd.concat([self.frame, copies], ignore_index=True)

    def finish(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        """Return the file contents and its answer key. Row 1 is the first data row."""
        frame = self.frame.sort_values("_order", kind="stable").reset_index(drop=True)
        frame.index += 1
        wrong = frame[~frame["_error"].isin(["", "original"])]
        truth = pd.DataFrame(
            {
                "source_file": f"{self.name}.csv",
                "source_row": wrong.index,
                "error": wrong["_error"],
                "expected": wrong["_expected"],
            }
        )
        return frame.drop(columns=["_order", "_error", "_expected"]), truth


def _shift_date(value: str, days: int) -> str:
    moment = pd.to_datetime(value, dayfirst="/" in value).to_pydatetime()
    return (moment + timedelta(days=days)).strftime("%Y-%m-%d")


def _blank(column: str, text: str = "") -> Change:
    return lambda row: {column: text}


def _spoil(tables: dict[str, pd.DataFrame], rng: np.random.Generator):
    """Yield (name, file contents, answer key) for each source file."""

    def start(name: str) -> ErrorInjector:
        return ErrorInjector(name, tables[name], rng)

    e = start("departments")
    yield e.name, *e.finish()

    e = start("vendors")
    e.restyle("vendor_name", 0.15, lambda v: f" {v.upper()} ")
    e.restyle("city", 0.1, lambda v: "Bangalore" if v == "Bengaluru" else v.lower())
    e.restyle_dates("onboarded_date")
    e.add_copies("same vendor listed twice", "DUPLICATE_ROW", 2)
    yield e.name, *e.finish()

    e = start("items")
    e.restyle("unit", 0.2, lambda v: {"NOS": "Nos.", "KG": "Kgs", "MTR": "mtr"}.get(v, v.lower()))
    e.restyle("category", 0.1, lambda v: v.lower())
    e.add_copies("same item listed twice", "DUPLICATE_ROW", 3)
    yield e.name, *e.finish()

    e = start("purchase_requests")
    e.restyle_dates("request_date", "needed_by_date")
    e.restyle("item_code", 0.02, lambda v: v.lower() + " ")
    e.corrupt("item left blank", "MISSING_VALUE", 40, _blank("item_code"))
    e.corrupt("quantity left blank", "MISSING_VALUE", 35, _blank("quantity", "N/A"))
    e.corrupt("impossible date", "INVALID_DATE", 20, _blank("request_date", "31/02/2025"))
    e.corrupt("department not in master", KEPT, 45, _blank("department_code", "XXX-000"))
    e.add_copies("exported twice", "DUPLICATE_ROW", 110)
    yield e.name, *e.finish()

    e = start("tenders")
    e.restyle_dates("published_date", "closing_date")
    e.restyle("estimated_value", 0.1, _indian_format)
    e.corrupt("publish date blank", "MISSING_VALUE", 3, _blank("published_date"))
    e.corrupt(
        "closes before it is published",
        "DATE_ORDER",
        2,
        lambda row: {"closing_date": _shift_date(row["published_date"], -7)},
    )
    e.add_copies("exported twice", "DUPLICATE_ROW", 3)
    yield e.name, *e.finish()

    e = start("tender_bids")
    e.restyle_dates("bid_date")
    e.restyle("bid_amount", 0.08, _indian_format)
    losing = ~e.frame["bid_number"].isin(_winning_bids(tables))
    e.corrupt("bid amount blank", "MISSING_VALUE", 6, _blank("bid_amount"), losing)
    e.add_copies("exported twice", "DUPLICATE_ROW", 10)
    e.add_copies(
        "tender does not exist",
        "UNKNOWN_TENDER",
        4,
        lambda row: {
            "bid_number": row["bid_number"].replace("TN", "TX"),
            "tender_number": row["tender_number"].replace("TN", "TX"),
        },
    )
    yield e.name, *e.finish()

    e = start("purchase_orders")
    e.restyle_dates("po_date")
    e.restyle("vendor_code", 0.03, lambda v: f" {v.lower()}")
    e.restyle("status", 0.04, lambda v: v.upper())
    e.corrupt("vendor left blank", "MISSING_VALUE", 24, _blank("vendor_code"))
    e.corrupt("vendor not in master", "UNKNOWN_VENDOR", 14, _blank("vendor_code", "V9999"))
    e.corrupt("impossible date", "INVALID_DATE", 12, _blank("po_date", "2025-13-05"))
    e.corrupt("dated after the cut-off", "FUTURE_DATE", 6, _blank("po_date", "2062-04-01"))
    e.corrupt("department left blank", KEPT, 30, _blank("department_code"))
    e.add_copies("exported twice", "DUPLICATE_ROW", 45)
    e.add_copies(
        "number reused for another vendor",
        "DUPLICATE_KEY",
        8,
        lambda row: {"vendor_code": "V0002" if row["vendor_code"] != "V0002" else "V0003"},
    )
    yield e.name, *e.finish()

    e = start("purchase_order_lines")
    e.restyle_dates("promised_date")
    e.restyle("unit_price", 0.06, _indian_format)
    e.restyle("quantity", 0.03, lambda v: f"{v}.0")
    e.corrupt("price left blank", "MISSING_VALUE", 48, _blank("unit_price"))
    e.corrupt("quantity left blank", "MISSING_VALUE", 32, _blank("quantity", "-"))
    e.corrupt("negative quantity", "NOT_POSITIVE", 20, lambda row: {"quantity": "-5"})
    e.corrupt("quantity is text", "INVALID_NUMBER", 10, _blank("quantity", "as per spec"))
    e.corrupt(
        "decimal point missing from price",
        "PRICE_OUT_OF_RANGE",
        22,
        lambda row: {"unit_price": row["unit_price"].replace(".", "").replace("₹", "")},
    )
    e.corrupt("item not in master", "UNKNOWN_ITEM", 26, _blank("item_code", "ITM-9999"))
    e.corrupt("promised before ordered", "DATE_ORDER", 15, _blank("promised_date", "2023-12-01"))
    e.add_copies("exported twice", "DUPLICATE_ROW", 85)
    e.add_copies(
        "order does not exist",
        "UNKNOWN_ORDER",
        18,
        lambda row: {"po_number": row["po_number"].replace("PO", "PX")},
    )
    yield e.name, *e.finish()

    e = start("deliveries")
    e.restyle_dates("receipt_date")
    e.corrupt("receipt date blank", "MISSING_VALUE", 55, _blank("receipt_date"))
    e.corrupt("received before ordered", "DATE_ORDER", 22, _blank("receipt_date", "01/03/2024"))
    e.corrupt(
        "extra zero in quantity",
        "QUANTITY_OUT_OF_RANGE",
        18,
        lambda row: {"quantity_received": row["quantity_received"] + "00"},
    )
    e.add_copies("exported twice", "DUPLICATE_ROW", 140)
    e.add_copies(
        "order line does not exist",
        "UNKNOWN_ORDER",
        15,
        lambda row: {
            "receipt_number": row["receipt_number"].replace("GR", "GX"),
            "line_number": "99",
        },
    )
    yield e.name, *e.finish()

    e = start("invoices")
    e.restyle_dates("invoice_date")
    e.restyle("amount", 0.07, _indian_format)
    e.corrupt("amount left blank", "MISSING_VALUE", 40, _blank("amount"))
    e.corrupt(
        "amount is not quantity x price",
        "AMOUNT_MISMATCH",
        25,
        lambda row: {"amount": f"{int(row['quantity_billed']) * 7 + 123457}.00"},
    )
    e.corrupt(
        "billed by a different vendor",
        "VENDOR_MISMATCH",
        15,
        lambda row: {"vendor_code": "V0001" if row["vendor_code"] != "V0001" else "V0004"},
    )
    e.add_copies("exported twice", "DUPLICATE_ROW", 95)
    yield e.name, *e.finish()


def _winning_bids(tables: dict[str, pd.DataFrame]) -> pd.Series:
    bids = tables["tender_bids"].merge(
        tables["tenders"][["tender_number", "awarded_vendor_code"]], on="tender_number"
    )
    return bids.loc[bids["vendor_code"] == bids["awarded_vendor_code"], "bid_number"]


def generate(seed: int, raw_dir: Path, truth_dir: Path) -> dict[str, int]:
    """Write all source files. The same seed always gives the same files."""
    tables = simulate(seed)
    # A separate random stream, so changing an error does not change the purchasing history.
    rng = np.random.default_rng([seed, 1])
    for folder in (raw_dir, truth_dir):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir(parents=True)

    counts, answers = {}, []
    for name, frame, truth in _spoil(tables, rng):
        frame.to_csv(raw_dir / f"{name}.csv", index=False, encoding="utf-8", lineterminator="\n")
        counts[name] = len(frame)
        answers.append(truth)
    pd.concat(answers).to_csv(truth_dir / "injected_errors.csv", index=False, lineterminator="\n")
    return counts
