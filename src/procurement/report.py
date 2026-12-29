"""Write the one-page findings and the rejected-rows workbook from the database."""

from __future__ import annotations

from pathlib import Path

import psycopg
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from psycopg.rows import dict_row

MIN_LINES_TO_JUDGE = 100  # vendors with fewer deliveries are too few to rank fairly

FIGURES_SQL = f"""
WITH total AS (
    SELECT
        max(value) FILTER (WHERE metric = 'Spend') AS spend,
        max(value) FILTER (WHERE metric = 'Order Lines') AS order_lines,
        max(value) FILTER (WHERE metric = 'Late Lines') AS late_lines,
        max(value) FILTER (WHERE metric = 'Judged Lines') AS judged_lines,
        max(value) FILTER (WHERE metric = 'Total Days Late') AS days_late,
        max(value) FILTER (WHERE metric = 'Paid Above Benchmark') AS above_benchmark,
        max(value) FILTER (WHERE metric = 'Price Overbilled') AS price_overbilled,
        max(value) FILTER (WHERE metric = 'Quantity Overbilled') AS quantity_overbilled
    FROM reporting.v_control_totals WHERE slice = 'Total'
),
orders AS (
    SELECT count(DISTINCT po_number) AS orders, count(DISTINCT vendor_key) AS vendors
    FROM mart.fact_order_line WHERE NOT is_cancelled
),
top_vendor AS (
    SELECT s.vendor_name AS top_vendor, s.share_of_spend AS top_vendor_share,
           p.late_rate AS top_vendor_late_rate
    FROM reporting.v_spend_by_vendor AS s
    JOIN reporting.v_vendor_performance AS p USING (vendor_code)
    WHERE s.spend_rank = 1
),
top_five AS (
    SELECT running_share AS top_five_share FROM reporting.v_spend_by_vendor WHERE spend_rank = 5
),
top_category AS (
    SELECT category_name AS top_category,
           sum(spend) / (SELECT spend FROM total) AS top_category_share
    FROM reporting.v_spend_by_category GROUP BY category_name ORDER BY sum(spend) DESC LIMIT 1
),
late_vendors AS (
    SELECT string_agg(vendor_name || ' (' || round(late_rate * 100) || '%)', ', '
                      ORDER BY late_rate DESC) AS late_vendors,
           min(late_rate) AS late_vendors_lowest_rate
    FROM (
        SELECT vendor_name, late_rate FROM reporting.v_vendor_performance
        WHERE judged_lines >= {MIN_LINES_TO_JUDGE} ORDER BY late_rate DESC LIMIT 4
    ) AS worst
),
season AS (
    SELECT
        sum(late_lines) FILTER (WHERE extract(month FROM month_start) IN (7, 8, 9))
            / sum(judged_lines) FILTER (WHERE extract(month FROM month_start) IN (7, 8, 9))
            AS monsoon_late_rate,
        sum(late_lines) FILTER (WHERE extract(month FROM month_start) NOT IN (7, 8, 9))
            / sum(judged_lines) FILTER (WHERE extract(month FROM month_start) NOT IN (7, 8, 9))
            AS other_late_rate
    FROM reporting.v_delivery_by_month
),
maintenance AS (
    SELECT
        max(share_of_spend_above_benchmark) FILTER (WHERE department_site = 'Maintenance, Hosur')
            AS hosur_above,
        max(share_of_spend_above_benchmark)
            FILTER (WHERE department_site = 'Maintenance, Bengaluru') AS bengaluru_above,
        max(paid_above_benchmark) FILTER (WHERE department_site = 'Maintenance, Hosur')
            AS hosur_amount,
        max(share_of_spend_above_benchmark)
            FILTER (WHERE department_site NOT IN ('Maintenance, Hosur', 'Unknown'))
            AS highest_other_department
    FROM reporting.v_price_difference_by_department WHERE buying_route = 'Direct'
),
steel AS (
    SELECT sum(paid_above_benchmark) AS steel_amount, max(vendors_used) AS steel_vendors,
           count(*) FILTER (WHERE place <= 3) AS steel_items_in_top_three
    FROM (
        SELECT *, rank() OVER (ORDER BY paid_above_benchmark DESC) AS place
        FROM reporting.v_price_difference_by_item
    ) AS ranked
    WHERE item_name LIKE 'SS 304 Sheet%'
),
tenders AS (
    SELECT
        max(completed_tenders) FILTER (WHERE category_name = 'All categories') AS tenders,
        max(average_cycle_days) FILTER (WHERE category_name = 'All categories') AS cycle_days,
        max(average_evaluation_days) FILTER (WHERE category_name = 'IT Equipment') AS it_days,
        max(average_evaluation_days) FILTER (WHERE category_name = 'Raw Materials') AS raw_days,
        max(average_bidding_days) FILTER (WHERE category_name = 'All categories') AS bidding_days
    FROM reporting.v_tender_stage_by_category
),
bids AS (
    SELECT
        max(award_against_estimate) FILTER (WHERE bid_band = '1-2 bids') AS few_bids,
        max(award_against_estimate) FILTER (WHERE bid_band = '4 or more bids') AS many_bids,
        max(awarded_tenders) FILTER (WHERE bid_band = '1-2 bids') AS few_bid_tenders,
        sum(awarded_tenders) AS awarded_tenders
    FROM reporting.v_tender_by_bid_count
),
invoices AS (
    SELECT count(*) FILTER (WHERE quantity_overbilled_amount > 0) AS overbilled_quantity_invoices,
           count(*) FILTER (WHERE price_overbilled_amount > 0) AS overbilled_price_invoices
    FROM reporting.v_invoice_exceptions
),
quality AS (
    SELECT sum(rows_read) AS rows_read, sum(rows_rejected) AS rows_rejected,
           (SELECT count(*) FROM audit.rejected_row
            WHERE source_file = 'purchase_order_lines.csv'
              AND reason_code NOT IN ('DUPLICATE_ROW', 'DUPLICATE_KEY')) AS lost_order_lines,
           (SELECT count(*) FROM mart.fact_order_line WHERE delivery_status = 'Unknown')
               AS unknown_lines,
           (SELECT as_of_date FROM mart.report_info) AS as_of_date
    FROM audit.file_summary
)
SELECT * FROM total, orders, top_vendor, top_five, top_category, late_vendors, season, maintenance,
              steel, tenders, bids, invoices, quality
"""


def crore(amount: object) -> str:
    return f"₹{float(amount) / 1e7:.1f} crore"


def lakh(amount: object) -> str:
    return f"₹{float(amount) / 1e5:.1f} lakh"


def percent(share: object, digits: int = 0) -> str:
    return f"{float(share) * 100:.{digits}f}%"


def check_claims(f: dict) -> None:
    """The findings are sentences, and sentences can go stale. Stop if one is no longer true."""
    late_rate = f["late_lines"] / f["judged_lines"]
    claims = {
        "about one line in four is late": 0.2 < late_rate < 0.3,
        "stainless sheet is the largest price case": f["steel_items_in_top_three"] == 3,
        "the largest vendor is later than average": f["top_vendor_late_rate"] > late_rate * 5 / 4,
        "the named vendors are later than average": f["late_vendors_lowest_rate"] > late_rate,
        "July to September is the late season": f["monsoon_late_rate"] > f["other_late_rate"],
        "Hosur maintenance overpays the most": f["hosur_above"] > f["highest_other_department"],
        "IT evaluation takes longer than raw materials": f["it_days"] > f["raw_days"],
        "few bids cost more than the estimate": f["few_bids"] > 0 > f["many_bids"],
    }
    stale = [claim for claim, holds in claims.items() if not holds]
    if stale:
        raise SystemExit(
            "The findings text no longer fits the data, so it was not written. Not true: "
            + "; ".join(stale)
        )


def _unwrap(text: str) -> str:
    """Join the lines of each paragraph. Figures change length, so fixed breaks look ragged."""
    lines: list[str] = []
    for line in text.splitlines():
        starts_block = not line or line.startswith(("#", "|", "- ", "**"))
        if starts_block or not lines or not lines[-1] or lines[-1].startswith(("#", "|")):
            lines.append(line)
        else:
            lines[-1] += " " + line.strip().removeprefix("> ")
    return "\n".join(lines) + "\n"


def findings_text(f: dict) -> str:
    late_rate = f["late_lines"] / f["judged_lines"]
    overbilled = f["price_overbilled"] + f["quantity_overbilled"]
    return _unwrap(f"""# Procurement findings, April 2024 to March 2026

> **This data is generated.** Vendors, prices and patterns are made up to show the method. Read the
> findings as examples, not as facts about a real company.

The team placed **{f["orders"]:,} orders worth {crore(f["spend"])}** (excluding GST) in two years.
Three things deserve attention first: the largest vendor is often late, one maintenance team pays
well above the usual price, and tenders with few bids cost more than planned.

## What we found

**1. Spend sits with a few vendors.** {f["top_category"]} are {percent(f["top_category_share"])} of
spend. Five of {f["vendors"]} vendors take {percent(f["top_five_share"])}, and {f["top_vendor"]} alone takes
{percent(f["top_vendor_share"])}.

**2. One delivery in four is late, and the largest vendor is worse.** {percent(late_rate)} of order
lines arrived late or are overdue, by {f["days_late"] / f["late_lines"]:.0f} days on average.
{f["top_vendor"]} is late on {percent(f["top_vendor_late_rate"])}. The vendors most often late are
{f["late_vendors"]}. Lines due from July to September are late {percent(f["monsoon_late_rate"])} of
the time, against {percent(f["other_late_rate"])} in other months.

**3. {crore(f["above_benchmark"])} was paid above the usual price.** That is
{percent(f["above_benchmark"] / f["spend"], 1)} of spend, measured against the median price for the
same item in the same quarter. On direct purchases, Hosur maintenance pays
{percent(f["hosur_above"], 1)} above ({lakh(f["hosur_amount"])}); Bengaluru maintenance, buying the
same kinds of item, pays {percent(f["bengaluru_above"], 1)}. Stainless steel sheet, bought from
{f["steel_vendors"]} vendors, is the largest single case at {lakh(f["steel_amount"])}.

**4. A tender takes {f["cycle_days"]:.0f} days from request to order.** Bidding takes about
{f["bidding_days"]:.0f} days everywhere. Evaluation is what varies: {f["it_days"]:.0f} days for IT
equipment, {f["raw_days"]:.0f} for raw materials. Tenders with one or two bids closed
{percent(f["few_bids"], 1)} above the estimate; those with four or more closed
{percent(-f["many_bids"], 1)} below it.

**5. Vendors billed {lakh(overbilled)} too much.** {f["overbilled_quantity_invoices"]} invoices ask
for more than was accepted, usually the same delivery billed twice ({lakh(f["quantity_overbilled"])}).
Another {lakh(f["price_overbilled"])} comes from prices above the order, on
{f["overbilled_price_invoices"]} invoices.

## What we recommend

| Action | Owner | Why |
|---|---|---|
| Agree delivery targets with {f["top_vendor"]}, and line up a second source | Head of purchasing | Finding 2 |
| Order earlier for July to September delivery | Purchase officers | Finding 2 |
| Set a yearly price list for stainless sheet and common maintenance spares | Category buyers | Finding 3 |
| Review urgent buying at Hosur maintenance | Maintenance head | Finding 3 |
| Set a time limit for IT tender evaluation, and invite at least four vendors | Tender committee | Finding 4 |
| Match every invoice to its order and receipt before paying | Accounts payable | Finding 5 |

## What to keep in mind

- Results are as of {f["as_of_date"]:%d %B %Y}. Paid above the usual price is an upper limit, not a
  promised saving: urgency, freight or small quantities can justify a higher price.
- {f["rows_rejected"]:,} of {f["rows_read"]:,} source rows were rejected, each with a reason.
  {f["lost_order_lines"]} of them are order lines that are not repeats, so true spend is slightly
  higher than shown.
- {f["unknown_lines"]} order lines are left out of the late rate because their delivery record was
  unusable.
- A tender with few bids may also be harder to supply, so more bids may not lower every price.
""")


def _write_sheet(book: Workbook, title: str, header: list[str], rows: list, widths: list[int]):
    sheet = book.create_sheet(title)
    sheet.append(header)
    for row in rows:
        sheet.append(list(row))
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="1F3A5F")
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    for number, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(number)].width = width
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    return sheet


def write_rejected_rows(conn: psycopg.Connection, path: Path) -> None:
    """A workbook the purchasing team can filter, fix and send back."""
    book = Workbook()
    book.remove(book.active)
    files = conn.execute(
        "SELECT source_file, rows_read, rows_accepted, rows_rejected, rows_repaired, rows_flagged "
        "FROM audit.file_summary ORDER BY rows_rejected DESC, source_file"
    ).fetchall()
    _write_sheet(
        book,
        "Files",
        ["File", "Rows read", "Accepted", "Rejected", "Accepted after repair", "Accepted, flagged"],
        files,
        [28, 12, 12, 12, 16, 16],
    )
    reasons = conn.execute(
        "SELECT reason_code, meaning, what_to_do, count(*) FROM reporting.v_rejected_rows "
        "GROUP BY 1, 2, 3 ORDER BY 4 DESC, 1"
    ).fetchall()
    _write_sheet(
        book, "Reasons", ["Reason", "Meaning", "What to do", "Rows"], reasons, [26, 52, 52, 10]
    )
    rows = conn.execute(
        "SELECT source_file, source_row + 1, record_key, reason_code, reason_detail, what_to_do, "
        "       (SELECT string_agg(key || ': ' || value, ' | ') FROM jsonb_each_text(raw_row)) "
        "FROM reporting.v_rejected_rows ORDER BY source_file, source_row"
    ).fetchall()
    _write_sheet(
        book,
        "Rejected rows",
        ["File", "Line in file", "Record", "Reason", "Detail", "What to do", "Original values"],
        rows,
        [26, 12, 24, 26, 56, 46, 110],
    )
    book.save(path)


def write_reports(conn: psycopg.Connection, folder: Path) -> list[Path]:
    folder.mkdir(exist_ok=True)
    with conn.cursor(row_factory=dict_row) as cursor:
        figures = cursor.execute(FIGURES_SQL).fetchone()
    check_claims(figures)
    findings, workbook = folder / "findings.md", folder / "rejected_rows.xlsx"
    findings.write_text(findings_text(figures), encoding="utf-8", newline="\n")
    write_rejected_rows(conn, workbook)
    return [findings, workbook]
