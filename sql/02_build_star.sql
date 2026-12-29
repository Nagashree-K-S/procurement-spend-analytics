-- Fill the star schema from staging. mart.report_info is filled first, by the loader.

INSERT INTO mart.dim_date
SELECT
    d::date,
    date_trunc('month', d)::date,
    to_char(d, 'Mon YYYY'),
    fy.label,
    fy.label || ' Q' || (((extract(month FROM d)::int + 8) % 12) / 3 + 1),
    (extract(month FROM d)::int + 8) % 12 + 1,
    to_char(d, 'Mon')
FROM generate_series(
        date '2024-04-01',
        -- Whole fiscal years, long enough to hold delivery dates promised after the cut-off.
        (SELECT as_of_date + interval '1 year' FROM mart.report_info),
        interval '1 day'
    ) AS d
CROSS JOIN LATERAL (
    SELECT 'FY' || to_char(d - interval '3 months', 'YYYY')
        || '-' || to_char(d + interval '9 months', 'YY') AS label
) AS fy;

INSERT INTO mart.dim_category
SELECT row_number() OVER (ORDER BY category), category
FROM (SELECT DISTINCT category FROM staging.items) AS c;

INSERT INTO mart.dim_vendor
SELECT row_number() OVER (ORDER BY vendor_code), vendor_code, vendor_name, city, category,
       payment_terms_days, is_msme = 'Y'
FROM staging.vendors
UNION ALL
SELECT 0, 'NONE', 'Not awarded', 'Not awarded', 'Not awarded', NULL, NULL;

INSERT INTO mart.dim_item
SELECT row_number() OVER (ORDER BY item_code), item_code, item_name, category, unit
FROM staging.items;

INSERT INTO mart.dim_department
SELECT row_number() OVER (ORDER BY department_code), department_code, department_name, site,
       department_name || ', ' || site
FROM staging.departments
UNION ALL
SELECT 0, 'UNKNOWN', 'Unknown', 'Unknown', 'Unknown';

------------------------------------------------------------------------------- order lines
WITH running_receipts AS (
    -- Part deliveries: running total per order line, in date order.
    SELECT
        po_number, line_number, receipt_date, quantity_received, quantity_rejected,
        sum(quantity_received) OVER (
            PARTITION BY po_number, line_number ORDER BY receipt_date, receipt_number
        ) AS received_so_far
    FROM staging.deliveries
),
receipts AS (
    SELECT
        l.po_number, l.line_number,
        sum(r.quantity_received) AS received_quantity,
        sum(r.quantity_received - r.quantity_rejected) AS accepted_quantity,
        min(r.receipt_date) FILTER (WHERE r.received_so_far >= l.quantity) AS completed_date
    FROM staging.purchase_order_lines AS l
    JOIN running_receipts AS r USING (po_number, line_number)
    GROUP BY l.po_number, l.line_number
),
rejected_receipts AS (
    -- Goods arrived, but the record was unusable. Repeats do not count: the first copy was kept.
    SELECT DISTINCT parent_key
    FROM audit.rejected_row
    WHERE source_file = 'deliveries.csv'
      AND reason_code NOT IN ('DUPLICATE_ROW', 'DUPLICATE_KEY')
),
lines AS (
    SELECT
        l.*, o.po_date, o.vendor_code, o.department_code, o.tender_number, o.via_tender,
        d.fiscal_quarter,
        o.status = 'Cancelled' AS is_cancelled,
        coalesce(r.received_quantity, 0) AS received_quantity,
        coalesce(r.accepted_quantity, 0) AS accepted_quantity,
        r.completed_date,
        x.parent_key IS NOT NULL AS has_rejected_receipt,
        info.as_of_date
    FROM staging.purchase_order_lines AS l
    JOIN staging.purchase_orders AS o USING (po_number)
    JOIN mart.dim_date AS d ON d.date_key = o.po_date
    CROSS JOIN mart.report_info AS info
    LEFT JOIN receipts AS r USING (po_number, line_number)
    LEFT JOIN rejected_receipts AS x ON x.parent_key = l.po_number || '/' || l.line_number
),
benchmarks AS (
    -- percentile_disc returns a price that was really paid, not an average of two.
    SELECT item_code, fiscal_quarter,
           percentile_disc(0.5) WITHIN GROUP (ORDER BY unit_price) AS benchmark_price
    FROM lines
    WHERE NOT is_cancelled
    GROUP BY item_code, fiscal_quarter
),
judged AS (
    SELECT
        lines.*, benchmarks.benchmark_price,
        CASE
            WHEN is_cancelled THEN 'Cancelled'
            WHEN completed_date <= promised_date THEN 'On time'
            WHEN completed_date > promised_date THEN 'Late'
            WHEN has_rejected_receipt THEN 'Unknown'
            WHEN promised_date < as_of_date THEN 'Overdue'
            ELSE 'Not due'
        END AS delivery_status
    FROM lines
    LEFT JOIN benchmarks
        ON benchmarks.item_code = lines.item_code
        AND benchmarks.fiscal_quarter = lines.fiscal_quarter
        AND NOT lines.is_cancelled
)
INSERT INTO mart.fact_order_line
SELECT
    row_number() OVER (ORDER BY j.po_number, j.line_number),
    j.po_number, j.line_number, j.tender_number, j.po_date, j.promised_date, j.completed_date,
    v.vendor_key, i.item_key, c.category_key, coalesce(dep.department_key, 0),
    CASE WHEN j.via_tender THEN 'Tender' ELSE 'Direct' END,
    j.is_cancelled, j.quantity, j.unit_price, j.quantity * j.unit_price,
    j.received_quantity, j.accepted_quantity, j.has_rejected_receipt, j.delivery_status,
    CASE j.delivery_status
        WHEN 'Late' THEN j.completed_date - j.promised_date
        WHEN 'Overdue' THEN j.as_of_date - j.promised_date
    END,
    j.benchmark_price,
    coalesce(greatest(j.unit_price - j.benchmark_price, 0) * j.quantity, 0)
FROM judged AS j
JOIN mart.dim_vendor AS v USING (vendor_code)
JOIN mart.dim_item AS i USING (item_code)
JOIN mart.dim_category AS c ON c.category_name = i.item_category
LEFT JOIN mart.dim_department AS dep ON dep.department_code = j.department_code;

------------------------------------------------------------------------------- invoices
WITH running_bills AS (
    SELECT
        i.*,
        sum(i.quantity_billed) OVER (
            PARTITION BY i.po_number, i.line_number ORDER BY i.invoice_date, i.invoice_number
        ) AS billed_so_far
    FROM staging.invoices AS i
)
INSERT INTO mart.fact_invoice
SELECT
    row_number() OVER (ORDER BY b.invoice_number),
    b.invoice_number, b.po_number, b.line_number, b.invoice_date,
    f.vendor_key, f.item_key, f.category_key, f.department_key,
    b.quantity_billed, b.unit_price_billed, f.unit_price, b.amount, b.gst_amount,
    greatest(b.unit_price_billed - f.unit_price, 0) * b.quantity_billed,
    CASE
        WHEN f.has_rejected_receipt THEN 0  -- the accepted quantity is not known
        -- Only the part of this bill that goes past the accepted quantity.
        ELSE least(greatest(b.billed_so_far - f.accepted_quantity, 0), b.quantity_billed)
             * f.unit_price
    END
FROM running_bills AS b
JOIN mart.fact_order_line AS f USING (po_number, line_number);

------------------------------------------------------------------------------- tenders
WITH bids AS (
    SELECT tender_number, count(*) AS readable
    FROM staging.tender_bids
    GROUP BY tender_number
),
unreadable_bids AS (
    -- A bid with a blank amount was still a bid, so it counts towards competition.
    SELECT parent_key AS tender_number, count(*) AS unreadable
    FROM audit.rejected_row
    WHERE source_file = 'tender_bids.csv'
      AND reason_code NOT IN ('DUPLICATE_ROW', 'DUPLICATE_KEY')
    GROUP BY parent_key
),
orders AS (
    SELECT tender_number, min(po_date) AS order_date
    FROM staging.purchase_orders
    WHERE tender_number IS NOT NULL
    GROUP BY tender_number
),
tenders AS (
    SELECT t.*, o.order_date,
           (coalesce(b.readable, 0) + coalesce(u.unreadable, 0))::int AS bids_received
    FROM staging.tenders AS t
    LEFT JOIN bids AS b USING (tender_number)
    LEFT JOIN unreadable_bids AS u USING (tender_number)
    LEFT JOIN orders AS o USING (tender_number)
)
INSERT INTO mart.fact_tender
SELECT
    row_number() OVER (ORDER BY t.tender_number),
    t.tender_number, c.category_key, coalesce(dep.department_key, 0), coalesce(v.vendor_key, 0),
    t.status, t.request_date, t.published_date, t.closing_date, t.award_date, t.order_date,
    t.bids_received,
    CASE
        WHEN t.bids_received = 0 THEN 'No bids yet'
        WHEN t.bids_received <= 2 THEN '1-2 bids'
        WHEN t.bids_received = 3 THEN '3 bids'
        ELSE '4 or more bids'
    END,
    t.estimated_value, won.bid_amount,
    t.order_date IS NOT NULL,
    CASE WHEN t.order_date IS NOT NULL THEN t.published_date - t.request_date END,
    CASE WHEN t.order_date IS NOT NULL THEN t.closing_date - t.published_date END,
    CASE WHEN t.order_date IS NOT NULL THEN t.award_date - t.closing_date END,
    t.order_date - t.award_date,
    t.order_date - t.request_date
FROM tenders AS t
JOIN mart.dim_category AS c ON c.category_name = t.category
LEFT JOIN mart.dim_department AS dep USING (department_code)
LEFT JOIN mart.dim_vendor AS v ON v.vendor_code = t.awarded_vendor_code
LEFT JOIN staging.tender_bids AS won
    ON won.tender_number = t.tender_number AND won.vendor_code = t.awarded_vendor_code;

CREATE INDEX ON mart.fact_order_line (vendor_key);
CREATE INDEX ON mart.fact_order_line (item_key, order_date);
CREATE INDEX ON mart.fact_invoice (vendor_key);
