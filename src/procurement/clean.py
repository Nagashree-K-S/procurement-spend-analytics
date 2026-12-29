"""Clean and check the source files.

Each row ends up accepted or rejected, never dropped silently. Harmless differences, such as date
formats and stray spaces, are repaired. Anything that would need a guess is rejected with a reason.
Money is held in paise (whole numbers) so that amounts stay exact.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from procurement.config import AS_OF_DATE
from procurement.masters import CATEGORIES
from procurement.reasons import REJECT_REASONS, WARNINGS

BLANKS = {"", "-", "N/A", "NA", "NULL", "NONE"}
DATE_FORMATS = {
    r"\d{4}-\d{2}-\d{2}": "%Y-%m-%d",
    r"\d{2}/\d{2}/\d{4}": "%d/%m/%Y",  # Indian order: day first
    r"\d{2}-[A-Za-z]{3}-\d{4}": "%d-%b-%Y",
}
MIN_PRICE_RATIO, MAX_PRICE_RATIO = 0.2, 5.0  # against the item's standard price
MAX_RECEIPT_RATIO = 1.10  # over-delivery up to 10% is normal

UNITS = {
    "nos.": "NOS",
    "kgs": "KG",
    **{u.lower(): u for u in ("NOS", "KG", "MTR", "ROLL", "PAIR", "REAM", "LTR", "CYL")},
}
CITIES = {"bangalore": "Bengaluru"}
CATEGORY_NAMES = {name.lower(): name for name, _, _ in CATEGORIES.values()}


def _choices(*values: str) -> dict[str, str]:
    return {value.lower(): value for value in values}


@dataclass(frozen=True)
class Column:
    name: str
    kind: str = "text"  # text, code, date, whole or money
    required: bool = True
    choices: dict[str, str] | None = None  # lower-case spelling -> standard spelling


@dataclass(frozen=True)
class CleanTable:
    name: str
    rows_read: int
    accepted: pd.DataFrame
    rejected: pd.DataFrame
    warnings: pd.DataFrame
    rows_repaired: int


def parse_dates(text: pd.Series) -> pd.Series:
    """Unreadable dates become NaT."""
    result = pd.Series(pd.NaT, index=text.index, dtype="datetime64[ns]")
    for pattern, date_format in DATE_FORMATS.items():
        match = text.str.fullmatch(pattern, na=False)
        parsed = pd.to_datetime(text[match], format=date_format, errors="coerce")
        # Years far from the data overflow nanosecond dates into errors, which is what we want.
        result[match] = parsed
    return result


def parse_numbers(text: pd.Series, scale: int) -> pd.Series:
    """Read numbers such as `₹1,20,500.00`. Unreadable values become missing.

    With scale 100 the result is in paise. More decimals than the scale allows is an error.
    """
    plain = text.str.replace(r"^(?:₹|Rs\.?)\s*|,", "", regex=True)
    decimals = r"(?:\.0+)?" if scale == 1 else r"(?:\.\d{1,2})?"
    plain = plain.where(plain.str.fullmatch(rf"-?\d{{1,12}}{decimals}", na=False))
    return (pd.to_numeric(plain).astype("Float64") * scale).round().astype("Int64")


class FileCleaner:
    """Applies checks to one file and keeps the reasons against each row."""

    def __init__(self, raw: pd.DataFrame, name: str, key: list[str], columns: list[Column]):
        missing = [c.name for c in columns if c.name not in raw]
        if missing:
            raise ValueError(f"{name}.csv is missing columns: {', '.join(missing)}")
        self.name, self.key, self.raw = name, key, raw
        self.data = pd.DataFrame(index=raw.index)
        self.repaired = pd.Series(False, index=raw.index)
        self.issues: list[pd.DataFrame] = []
        self.notes: list[pd.DataFrame] = []
        for column in columns:
            self._read(column)

    def _read(self, column: Column) -> None:
        raw = self.raw[column.name]
        text = raw.str.strip().str.replace(r"\s+", " ", regex=True)
        text = text.mask(text.str.upper().isin(BLANKS))
        filled = text.notna()

        if column.kind == "date":
            values = parse_dates(text)
            standard = values.dt.strftime("%Y-%m-%d")
            self.reject(filled & values.isna(), "INVALID_DATE", column.name + " is '", raw, "'")
        elif column.kind in ("whole", "money"):
            scale = 100 if column.kind == "money" else 1
            values = parse_numbers(text, scale)
            # As objects: a whole-number column with gaps would otherwise turn into floats.
            standard = values.astype(object).map(
                lambda v: f"{v // 100}.{v % 100:02d}" if scale == 100 else str(v),
                na_action="ignore",
            )
            self.reject(filled & values.isna(), "INVALID_NUMBER", column.name + " is '", raw, "'")
        else:
            values = text.str.upper() if column.kind == "code" else text
            if column.choices is not None:
                values = text.str.lower().map(column.choices)
                self.reject(
                    filled & values.isna(), "INVALID_VALUE", column.name + " is '", raw, "'"
                )
            standard = values
        if column.required:
            self.reject(~filled, "MISSING_VALUE", column.name + " is blank")
        self.data[column.name] = values
        self.repaired |= (standard != raw) & values.notna()

    def _record(self, log: list, mask: pd.Series, code: str, parts: tuple) -> None:
        mask = mask.fillna(False).astype(bool)
        if not mask.any():
            return
        detail = pd.Series("", index=self.raw.index[mask])
        for part in parts:
            detail = detail + (part[mask].astype(str) if isinstance(part, pd.Series) else part)
        log.append(pd.DataFrame({"code": code, "detail": detail}))

    def reject(self, mask: pd.Series, code: str, *detail: str | pd.Series) -> None:
        assert code in REJECT_REASONS, code
        self._record(self.issues, mask, code, detail)

    def warn(self, mask: pd.Series, code: str, *detail: str | pd.Series) -> None:
        assert code in WARNINGS, code
        self._record(self.notes, mask, code, detail)

    def require_positive(self, *columns: str) -> None:
        for name in columns:
            self.reject(self.data[name] <= 0, "NOT_POSITIVE", f"{name} is ", self.raw[name])

    def require_not_future(self, *columns: str) -> None:
        for name in columns:
            late = self.data[name] > pd.Timestamp(AS_OF_DATE)
            self.reject(late, "FUTURE_DATE", f"{name} is ", self.raw[name])

    def require_order(self, earlier: str, later: str) -> None:
        self.reject(
            self.data[later] < self.data[earlier],
            "DATE_ORDER",
            f"{later} ",
            self.raw[later],
            f" is before {earlier} ",
            self.data[earlier].dt.strftime("%Y-%m-%d"),
        )

    def require_known(self, column: str, known: pd.Series, code: str) -> None:
        unknown = self.data[column].notna() & ~self.data[column].isin(known)
        self.reject(unknown, code, f"{column} '", self.data[column], "' is not in the list")

    def attach_parent(
        self, keys: list[str], parent: CleanTable, columns: dict[str, str], unknown_code: str
    ) -> None:
        """Look up parent columns, and reject rows whose parent is missing or was rejected."""
        found = self.data[keys].merge(
            parent.accepted[keys + list(columns)].rename(columns=columns),
            on=keys, how="left", indicator=True, validate="m:1",
        )  # fmt: skip
        found.index = self.data.index
        orphan = (found["_merge"] == "left_only") & self.data[keys].notna().all(axis=1)
        own_key = _join_key(self.data, keys)
        was_rejected = own_key.isin(parent.rejected["record_key"])
        label = f"{parent.name}.csv "
        self.reject(orphan & was_rejected, "PARENT_REJECTED", label, own_key, " was rejected")
        self.reject(orphan & ~was_rejected, unknown_code, label, own_key, " does not exist")
        for column in columns.values():
            self.data[column] = found[column]

    def drop_broken_links(self, column: str, known: pd.Series) -> None:
        broken = self.data[column].notna() & ~self.data[column].isin(known)
        self.warn(broken, "MISSING_LINK", f"{column} ", self.data[column], " was not loaded")
        self.data[column] = self.data[column].mask(broken)

    def drop_unknown_departments(self, known: pd.Series) -> None:
        unknown = ~self.data["department_code"].isin(known)
        shown = self.raw["department_code"]
        self.warn(unknown, "UNKNOWN_DEPARTMENT", "department_code is '", shown, "'")
        self.data["department_code"] = self.data["department_code"].mask(unknown)

    def _reject_duplicates(self, columns: list[str]) -> None:
        """Only valid rows compete, so a bad row never pushes out a good one."""
        bad = pd.concat(self.issues).index if self.issues else []
        valid = self.data.loc[~self.data.index.isin(bad), columns]
        first_row = valid.index.to_series().groupby([valid[k] for k in self.key]).transform("min")
        repeat = valid.index.to_series() != first_row
        repeats = valid[repeat]
        originals = valid.loc[first_row[repeat]].set_axis(repeats.index)
        same = ((repeats == originals) | (repeats.isna() & originals.isna())).all(axis=1)
        same_everywhere = same.astype(bool).reindex(self.data.index)  # missing = not a repeat
        first = first_row.reindex(self.data.index).astype("Int64").astype(str)
        self.reject(same_everywhere == True, "DUPLICATE_ROW", "Same as row ", first)  # noqa: E712
        self.reject(
            same_everywhere == False,  # noqa: E712
            "DUPLICATE_KEY",
            " and ".join(self.key) + " already used in row ",
            first,
        )

    def finish(self, parent_key: list[str] | None = None) -> CleanTable:
        self._reject_duplicates([c for c in self.data if c in self.raw])
        issues = pd.concat(self.issues) if self.issues else _no_issues()
        # The first problem found is the main reason. The detail lists all of them.
        reasons = issues.groupby(level=0, sort=True).agg({"code": "first", "detail": "; ".join})
        rejected_rows = reasons.index
        accepted = self.data.drop(index=rejected_rows)
        accepted.insert(0, "source_row", accepted.index)

        file = f"{self.name}.csv"
        rejected = pd.DataFrame(
            {
                "source_file": file,
                "source_row": rejected_rows,
                "record_key": _join_key(self.data, self.key).loc[rejected_rows].to_numpy(),
                "parent_key": (
                    _join_key(self.data, parent_key).loc[rejected_rows].to_numpy()
                    if parent_key
                    else None
                ),
                "reason_code": reasons["code"].to_numpy(),
                "reason_detail": reasons["detail"].to_numpy(),
                "raw_row": self.raw.loc[rejected_rows].to_dict("records"),
            }
        )
        notes = pd.concat(self.notes) if self.notes else _no_issues()
        notes = notes[~notes.index.isin(rejected_rows)]
        warnings = pd.DataFrame(
            {
                "source_file": file,
                "source_row": notes.index,
                "warning_code": notes["code"].to_numpy(),
                "warning_detail": notes["detail"].to_numpy(),
            }
        )
        repaired = int(self.repaired.drop(index=rejected_rows).sum())
        return CleanTable(self.name, len(self.raw), accepted, rejected, warnings, repaired)


def _no_issues() -> pd.DataFrame:
    return pd.DataFrame({"code": pd.Series(dtype=str), "detail": pd.Series(dtype=str)})


def _join_key(data: pd.DataFrame, keys: list[str]) -> pd.Series:
    """PO2425-00001 and line 2 become `PO2425-00001/2`. A missing part shows as `?`."""
    parts = [data[key].astype("string").fillna("?") for key in keys]
    joined = parts[0]
    for part in parts[1:]:
        joined = joined + "/" + part
    return joined


def read_source(raw_dir: Path, name: str) -> pd.DataFrame:
    """Read a file as plain text. Row 1 is the first data row."""
    frame = pd.read_csv(
        raw_dir / f"{name}.csv", dtype=str, keep_default_na=False, encoding="utf-8-sig"
    )
    frame.index = pd.RangeIndex(1, len(frame) + 1)
    return frame


def clean_all(raw_dir: Path) -> dict[str, CleanTable]:
    """Clean every file, parents before children."""
    done: dict[str, CleanTable] = {}

    def open_file(name: str, key: list[str], *columns: Column) -> FileCleaner:
        return FileCleaner(read_source(raw_dir, name), name, key, list(columns))

    def known(table: str, column: str) -> pd.Series:
        return done[table].accepted[column]

    order_line = ["po_number", "line_number"]

    f = open_file(
        "departments",
        ["department_code"],
        Column("department_code", "code"),
        Column("department_name"),
        Column("site"),
    )
    done[f.name] = f.finish()

    f = open_file(
        "vendors",
        ["vendor_code"],
        Column("vendor_code", "code"),
        Column("vendor_name"),
        Column("city"),
        Column("category", choices=CATEGORY_NAMES),
        Column("payment_terms_days", "whole"),
        Column("is_msme", choices=_choices("Y", "N")),
        Column("onboarded_date", "date"),
    )
    f.data["vendor_name"] = f.data["vendor_name"].str.title()
    f.data["city"] = f.data["city"].map(lambda v: CITIES.get(v.lower(), v.title()), "ignore")
    done[f.name] = f.finish()

    f = open_file(
        "items",
        ["item_code"],
        Column("item_code", "code"),
        Column("item_name"),
        Column("category", choices=CATEGORY_NAMES),
        Column("unit", choices=UNITS),
        Column("standard_price", "money"),
    )
    f.require_positive("standard_price")
    done[f.name] = f.finish()

    f = open_file(
        "purchase_requests",
        ["request_number"],
        Column("request_number", "code"),
        Column("request_date", "date"),
        Column("department_code", "code", required=False),
        Column("requested_by", "code"),
        Column("item_code", "code"),
        Column("quantity", "whole"),
        Column("needed_by_date", "date"),
        Column("status", choices=_choices("Approved", "Rejected")),
    )
    f.require_positive("quantity")
    f.require_not_future("request_date")
    f.require_order("request_date", "needed_by_date")
    f.require_known("item_code", known("items", "item_code"), "UNKNOWN_ITEM")
    f.drop_unknown_departments(known("departments", "department_code"))
    done[f.name] = f.finish()

    f = open_file(
        "tenders",
        ["tender_number"],
        Column("tender_number", "code"),
        Column("category", choices=CATEGORY_NAMES),
        Column("department_code", "code", required=False),
        Column("request_date", "date"),
        Column("published_date", "date"),
        Column("closing_date", "date"),
        Column("award_date", "date", required=False),
        Column("awarded_vendor_code", "code", required=False),
        Column("estimated_value", "money"),
        Column("status", choices=_choices("Awarded", "Cancelled", "Open")),
    )
    awarded = f.data["status"] == "Awarded"
    for column in ("award_date", "awarded_vendor_code"):
        blank = awarded & (f.raw[column].str.strip() == "")
        f.reject(blank, "MISSING_VALUE", f"{column} is blank on an awarded tender")
    f.require_positive("estimated_value")
    f.require_not_future("request_date", "published_date", "award_date")
    f.require_order("request_date", "published_date")
    f.require_order("published_date", "closing_date")
    f.require_order("closing_date", "award_date")
    f.require_known("awarded_vendor_code", known("vendors", "vendor_code"), "UNKNOWN_VENDOR")
    f.drop_unknown_departments(known("departments", "department_code"))
    done[f.name] = f.finish()

    f = open_file(
        "tender_bids",
        ["bid_number"],
        Column("bid_number", "code"),
        Column("tender_number", "code"),
        Column("vendor_code", "code"),
        Column("bid_date", "date"),
        Column("bid_amount", "money"),
        Column("is_compliant", choices=_choices("Y", "N")),
    )
    f.require_positive("bid_amount")
    f.require_not_future("bid_date")
    f.require_known("vendor_code", known("vendors", "vendor_code"), "UNKNOWN_VENDOR")
    f.attach_parent(["tender_number"], done["tenders"], {}, "UNKNOWN_TENDER")
    done[f.name] = f.finish(parent_key=["tender_number"])

    f = open_file(
        "purchase_orders",
        ["po_number"],
        Column("po_number", "code"),
        Column("po_date", "date"),
        Column("vendor_code", "code"),
        Column("department_code", "code", required=False),
        Column("tender_number", "code", required=False),
        Column("status", choices=_choices("Issued", "Cancelled")),
    )
    f.require_not_future("po_date")
    f.require_known("vendor_code", known("vendors", "vendor_code"), "UNKNOWN_VENDOR")
    f.drop_unknown_departments(known("departments", "department_code"))
    f.data["via_tender"] = f.data["tender_number"].notna()
    f.drop_broken_links("tender_number", known("tenders", "tender_number"))
    done[f.name] = f.finish()

    f = open_file(
        "purchase_order_lines",
        order_line,
        Column("po_number", "code"),
        Column("line_number", "whole"),
        Column("request_number", "code", required=False),
        Column("item_code", "code"),
        Column("quantity", "whole"),
        Column("unit_price", "money"),
        Column("promised_date", "date"),
    )
    f.require_positive("quantity", "unit_price")
    f.require_known("item_code", known("items", "item_code"), "UNKNOWN_ITEM")
    standard = f.data["item_code"].map(
        done["items"].accepted.set_index("item_code")["standard_price"]
    )
    ratio = f.data["unit_price"] / standard
    f.reject(
        (f.data["unit_price"] > 0) & ((ratio < MIN_PRICE_RATIO) | (ratio > MAX_PRICE_RATIO)),
        "PRICE_OUT_OF_RANGE",
        "unit_price ",
        f.raw["unit_price"],
        " is ",
        ratio.astype("Float64").round(2),
        " times the standard price",
    )
    f.attach_parent(["po_number"], done["purchase_orders"], {"po_date": "po_date"}, "UNKNOWN_ORDER")
    f.require_order("po_date", "promised_date")
    f.drop_broken_links("request_number", known("purchase_requests", "request_number"))
    done[f.name] = f.finish(parent_key=["po_number"])

    # What receipts and invoices need to know about their order line.
    lines = done["purchase_order_lines"]
    vendors_by_order = done["purchase_orders"].accepted.set_index("po_number")["vendor_code"]
    lines.accepted["order_vendor"] = lines.accepted["po_number"].map(vendors_by_order)
    ordered = {"po_date": "po_date", "quantity": "quantity_ordered", "order_vendor": "order_vendor"}

    f = open_file(
        "deliveries",
        ["receipt_number"],
        Column("receipt_number", "code"),
        Column("po_number", "code"),
        Column("line_number", "whole"),
        Column("receipt_date", "date"),
        Column("quantity_received", "whole"),
        Column("quantity_rejected", "whole"),
    )
    f.require_positive("quantity_received")
    f.require_not_future("receipt_date")
    f.attach_parent(order_line, lines, ordered, "UNKNOWN_ORDER")
    f.require_order("po_date", "receipt_date")
    f.reject(
        f.data["quantity_received"] > f.data["quantity_ordered"] * MAX_RECEIPT_RATIO,
        "QUANTITY_OUT_OF_RANGE",
        "quantity_received ",
        f.raw["quantity_received"],
        " against ",
        f.data["quantity_ordered"],
        " ordered",
    )
    wrong = f.data["quantity_rejected"]
    f.reject(
        (wrong < 0) | (wrong > f.data["quantity_received"]),
        "INVALID_VALUE",
        "quantity_rejected is ",
        f.raw["quantity_rejected"],
    )
    done[f.name] = f.finish(parent_key=order_line)

    f = open_file(
        "invoices",
        ["invoice_number"],
        Column("invoice_number", "code"),
        Column("vendor_code", "code"),
        Column("po_number", "code"),
        Column("line_number", "whole"),
        Column("invoice_date", "date"),
        Column("quantity_billed", "whole"),
        Column("unit_price_billed", "money"),
        Column("amount", "money"),
        Column("gst_amount", "money"),
    )
    f.require_positive("quantity_billed", "unit_price_billed", "amount")
    f.require_not_future("invoice_date")
    f.require_known("vendor_code", known("vendors", "vendor_code"), "UNKNOWN_VENDOR")
    f.attach_parent(order_line, lines, ordered, "UNKNOWN_ORDER")
    f.require_order("po_date", "invoice_date")
    expected = f.data["quantity_billed"] * f.data["unit_price_billed"]
    f.reject(
        f.data["amount"] != expected,
        "AMOUNT_MISMATCH",
        "amount is ",
        f.raw["amount"],
        " but ",
        f.raw["quantity_billed"],
        " x ",
        f.raw["unit_price_billed"],
        " is different",
    )
    f.reject(
        f.data["order_vendor"].notna() & (f.data["vendor_code"] != f.data["order_vendor"]),
        "VENDOR_MISMATCH",
        "billed by ",
        f.data["vendor_code"],
        " but ordered from ",
        f.data["order_vendor"],
    )
    done[f.name] = f.finish(parent_key=order_line)

    return done
