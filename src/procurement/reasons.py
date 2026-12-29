"""Why a row was rejected or flagged, in words the purchasing team can act on."""

from __future__ import annotations

# code: (what it means, what to do about it)
REJECT_REASONS: dict[str, tuple[str, str]] = {
    "MISSING_VALUE": ("A required value is blank", "Fill in the value in the source system"),
    "INVALID_DATE": ("A date cannot be read or does not exist", "Correct the date"),
    "INVALID_NUMBER": ("A number cannot be read", "Enter a plain number"),
    "INVALID_VALUE": ("The value is not in the allowed list", "Use one of the allowed values"),
    "NOT_POSITIVE": ("The value must be more than zero", "Correct the value"),
    "FUTURE_DATE": ("The date is after the reporting cut-off", "Correct the date"),
    "DATE_ORDER": ("The dates are in an impossible order", "Check both dates"),
    "PRICE_OUT_OF_RANGE": (
        "The price is far from the item's standard price",
        "Check the decimal point and the unit",
    ),
    "QUANTITY_OUT_OF_RANGE": (
        "The quantity received is far above the quantity ordered",
        "Check the receipt",
    ),
    "AMOUNT_MISMATCH": (
        "The invoice amount is not quantity x price",
        "Ask the vendor for a corrected invoice",
    ),
    "VENDOR_MISMATCH": (
        "The invoice is from a different vendor than the order",
        "Check which order the invoice belongs to",
    ),
    "UNKNOWN_VENDOR": ("The vendor is not in the vendor list", "Add the vendor or fix the code"),
    "UNKNOWN_ITEM": ("The item is not in the item list", "Add the item or fix the code"),
    "UNKNOWN_ORDER": ("The order or order line does not exist", "Fix the order number"),
    "UNKNOWN_TENDER": ("The tender does not exist", "Fix the tender number"),
    "PARENT_REJECTED": (
        "The record this row belongs to was rejected",
        "Fix the parent record first; this row will then load",
    ),
    "DUPLICATE_ROW": ("An exact repeat of an earlier row", "None needed; the first copy was kept"),
    "DUPLICATE_KEY": (
        "The number was already used by a different record",
        "Find out which record is right; the first was kept",
    ),
}

# The row is kept, but something about it is worth knowing.
WARNINGS: dict[str, str] = {
    "UNKNOWN_DEPARTMENT": "Department is blank or not in the list, so it is reported as Unknown",
    "MISSING_LINK": "The linked request or tender was not loaded, so the link was removed",
}

DUPLICATE_CODES = ("DUPLICATE_ROW", "DUPLICATE_KEY")
