-- One or more views per business question. See docs/business_questions.md for the definitions.

----------------------------------------------------------------- 1. Where does the money go?
CREATE VIEW reporting.v_spend_by_vendor AS
WITH spend AS (
    SELECT v.vendor_code, v.vendor_name, v.vendor_category,
           count(*) AS order_lines, sum(f.order_amount) AS spend
    FROM mart.fact_order_line AS f
    JOIN mart.dim_vendor AS v USING (vendor_key)
    WHERE NOT f.is_cancelled
    GROUP BY v.vendor_code, v.vendor_name, v.vendor_category
)
SELECT
    rank() OVER (ORDER BY spend DESC) AS spend_rank,
    *,
    spend / sum(spend) OVER () AS share_of_spend,
    sum(spend) OVER (ORDER BY spend DESC, vendor_code) / sum(spend) OVER () AS running_share
FROM spend;

CREATE VIEW reporting.v_spend_by_category AS
SELECT
    c.category_name, d.fiscal_year,
    sum(f.order_amount) AS spend,
    sum(f.order_amount) FILTER (WHERE f.buying_route = 'Tender') AS tender_spend,
    sum(f.order_amount) / sum(sum(f.order_amount)) OVER (PARTITION BY d.fiscal_year)
        AS share_of_year
FROM mart.fact_order_line AS f
JOIN mart.dim_category AS c USING (category_key)
JOIN mart.dim_date AS d ON d.date_key = f.order_date
WHERE NOT f.is_cancelled
GROUP BY c.category_name, d.fiscal_year;

CREATE VIEW reporting.v_spend_by_department AS
SELECT dep.department_site, dep.site, count(*) AS order_lines, sum(f.order_amount) AS spend
FROM mart.fact_order_line AS f
JOIN mart.dim_department AS dep USING (department_key)
WHERE NOT f.is_cancelled
GROUP BY dep.department_site, dep.site;

CREATE VIEW reporting.v_spend_by_month AS
WITH monthly AS (
    SELECT d.month_start, d.month_label, d.fiscal_year, sum(f.order_amount) AS spend
    FROM mart.fact_order_line AS f
    JOIN mart.dim_date AS d ON d.date_key = f.order_date
    WHERE NOT f.is_cancelled
    GROUP BY d.month_start, d.month_label, d.fiscal_year
)
SELECT *, lag(spend, 12) OVER (ORDER BY month_start) AS spend_same_month_last_year
FROM monthly;

----------------------------------------------------------------- 2. Which vendors deliver late?
CREATE VIEW reporting.v_vendor_performance AS
WITH totals AS (
    SELECT
        v.vendor_code, v.vendor_name, v.vendor_category,
        sum(f.order_amount) AS spend,
        count(*) FILTER (WHERE f.delivery_status IN ('On time', 'Late', 'Overdue')) AS judged_lines,
        count(*) FILTER (WHERE f.delivery_status IN ('Late', 'Overdue')) AS late_lines,
        count(*) FILTER (WHERE f.delivery_status = 'Overdue') AS overdue_lines,
        count(*) FILTER (WHERE f.delivery_status = 'Unknown') AS unknown_lines,
        avg(f.days_late) AS average_days_late,
        sum(f.order_amount) FILTER (WHERE f.delivery_status IN ('Late', 'Overdue')) AS late_spend
    FROM mart.fact_order_line AS f
    JOIN mart.dim_vendor AS v USING (vendor_key)
    WHERE NOT f.is_cancelled
    GROUP BY v.vendor_code, v.vendor_name, v.vendor_category
)
SELECT
    *,
    late_lines::numeric / nullif(judged_lines, 0) AS late_rate,
    rank() OVER (ORDER BY late_lines::numeric / nullif(judged_lines, 0) DESC NULLS LAST)
        AS late_rank
FROM totals;

CREATE VIEW reporting.v_delivery_by_month AS
SELECT
    d.month_start, d.month_label,
    count(*) AS judged_lines,
    count(f.days_late) AS late_lines,
    count(f.days_late)::numeric / count(*) AS late_rate
FROM mart.fact_order_line AS f
JOIN mart.dim_date AS d ON d.date_key = f.promised_date
WHERE f.delivery_status IN ('On time', 'Late', 'Overdue')
GROUP BY d.month_start, d.month_label;

----------------------------------------------- 3. Where do we pay different prices for one item?
CREATE VIEW reporting.v_price_difference_by_item AS
SELECT
    i.item_code, i.item_name, i.item_category, i.unit,
    count(*) AS order_lines,
    count(DISTINCT f.vendor_key) AS vendors_used,
    min(f.unit_price) AS lowest_price,
    max(f.unit_price) AS highest_price,
    max(f.unit_price) / min(f.unit_price) - 1 AS price_spread,
    sum(f.order_amount) AS spend,
    sum(f.paid_above_benchmark) AS paid_above_benchmark
FROM mart.fact_order_line AS f
JOIN mart.dim_item AS i USING (item_key)
WHERE NOT f.is_cancelled
GROUP BY i.item_code, i.item_name, i.item_category, i.unit;

CREATE VIEW reporting.v_price_difference_by_vendor AS
SELECT
    v.vendor_code, v.vendor_name, v.vendor_category,
    sum(f.order_amount) AS spend,
    sum(f.paid_above_benchmark) AS paid_above_benchmark,
    sum(f.paid_above_benchmark) / sum(f.order_amount) AS share_of_spend_above_benchmark
FROM mart.fact_order_line AS f
JOIN mart.dim_vendor AS v USING (vendor_key)
WHERE NOT f.is_cancelled
GROUP BY v.vendor_code, v.vendor_name, v.vendor_category;

CREATE VIEW reporting.v_price_difference_by_department AS
SELECT
    dep.department_site, f.buying_route,
    sum(f.order_amount) AS spend,
    sum(f.paid_above_benchmark) AS paid_above_benchmark,
    sum(f.paid_above_benchmark) / sum(f.order_amount) AS share_of_spend_above_benchmark
FROM mart.fact_order_line AS f
JOIN mart.dim_department AS dep USING (department_key)
WHERE NOT f.is_cancelled
GROUP BY dep.department_site, f.buying_route;

----------------------------------------------------------------- 4. How long do tenders take?
CREATE VIEW reporting.v_tender_stage_by_category AS
SELECT
    coalesce(c.category_name, 'All categories') AS category_name,
    count(*) AS completed_tenders,
    avg(t.preparation_days) AS average_preparation_days,
    avg(t.bidding_days) AS average_bidding_days,
    avg(t.evaluation_days) AS average_evaluation_days,
    avg(t.ordering_days) AS average_ordering_days,
    avg(t.cycle_days) AS average_cycle_days,
    percentile_cont(0.9) WITHIN GROUP (ORDER BY t.cycle_days) AS slowest_tenth_days
FROM mart.fact_tender AS t
JOIN mart.dim_category AS c USING (category_key)
WHERE t.is_completed
GROUP BY ROLLUP (c.category_name);

CREATE VIEW reporting.v_tender_by_bid_count AS
SELECT
    bid_band,
    count(*) AS awarded_tenders,
    sum(estimated_value) AS estimated_value,
    sum(awarded_amount) AS awarded_amount,
    sum(awarded_amount) / sum(estimated_value) - 1 AS award_against_estimate
FROM mart.fact_tender
WHERE awarded_amount IS NOT NULL
GROUP BY bid_band;

------------------------------------------ 5. Are we billed for more than we ordered or received?
CREATE VIEW reporting.v_invoice_exceptions AS
SELECT
    f.invoice_number, f.invoice_date, v.vendor_name, f.po_number, f.line_number, i.item_name,
    f.quantity_billed, f.order_unit_price, f.unit_price_billed, f.invoice_amount,
    f.price_overbilled_amount, f.quantity_overbilled_amount,
    f.price_overbilled_amount + f.quantity_overbilled_amount AS overbilled_amount,
    CASE
        WHEN f.quantity_overbilled_amount = 0 THEN 'Price above order'
        WHEN f.price_overbilled_amount = 0 THEN 'Quantity above received'
        ELSE 'Both'
    END AS problem
FROM mart.fact_invoice AS f
JOIN mart.dim_vendor AS v USING (vendor_key)
JOIN mart.dim_item AS i USING (item_key)
WHERE f.price_overbilled_amount > 0 OR f.quantity_overbilled_amount > 0;

----------------------------------------------------------------- Data quality
CREATE VIEW reporting.v_rejected_rows AS
SELECT r.source_file, r.source_row, r.record_key, r.reason_code, m.meaning, r.reason_detail,
       m.what_to_do, r.raw_row
FROM audit.rejected_row AS r
JOIN audit.reject_reason AS m USING (reason_code);

-------------------------------------------------------- Totals that Power BI must match exactly
-- Only sums and counts: if these agree, every ratio built from them agrees too.
CREATE VIEW reporting.v_control_totals AS
WITH facts AS (
    SELECT d.fiscal_year, f.category_key, m.metric, m.value
    FROM mart.fact_order_line AS f
    JOIN mart.dim_date AS d ON d.date_key = f.order_date
    CROSS JOIN LATERAL (VALUES
        ('Spend', f.order_amount),
        ('Order Lines', 1),
        ('Judged Lines', (f.delivery_status IN ('On time', 'Late', 'Overdue'))::int),
        ('Late Lines', (f.days_late IS NOT NULL)::int),
        ('Total Days Late', coalesce(f.days_late, 0)),
        ('Paid Above Benchmark', f.paid_above_benchmark)
    ) AS m (metric, value)
    WHERE NOT f.is_cancelled
    UNION ALL
    SELECT d.fiscal_year, f.category_key, m.metric, m.value
    FROM mart.fact_invoice AS f
    JOIN mart.dim_date AS d ON d.date_key = f.invoice_date
    CROSS JOIN LATERAL (VALUES
        ('Invoiced Amount', f.invoice_amount),
        ('Price Overbilled', f.price_overbilled_amount),
        ('Quantity Overbilled', f.quantity_overbilled_amount)
    ) AS m (metric, value)
    UNION ALL
    SELECT d.fiscal_year, t.category_key, m.metric, m.value
    FROM mart.fact_tender AS t
    JOIN mart.dim_date AS d ON d.date_key = t.published_date
    CROSS JOIN LATERAL (VALUES
        ('Tenders', 1),
        ('Completed Tenders', t.is_completed::int),
        ('Total Cycle Days', coalesce(t.cycle_days, 0))
    ) AS m (metric, value)
)
SELECT
    f.metric,
    CASE WHEN f.fiscal_year IS NOT NULL THEN 'Fiscal year'
         WHEN c.category_name IS NOT NULL THEN 'Category'
         ELSE 'Total' END AS slice,
    coalesce(f.fiscal_year, c.category_name, 'All') AS member,
    sum(f.value)::numeric(20, 2) AS value
FROM facts AS f
JOIN mart.dim_category AS c USING (category_key)
GROUP BY GROUPING SETS ((f.metric), (f.metric, f.fiscal_year), (f.metric, c.category_name));

----------------------------------------------------------------- Read-only access for Power BI
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'procurement_report') THEN
        GRANT USAGE ON SCHEMA mart, reporting TO procurement_report;
        GRANT SELECT ON ALL TABLES IN SCHEMA mart, reporting TO procurement_report;
    END IF;
END
$$;
