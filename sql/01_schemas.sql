-- Rebuild every layer from scratch. The loader runs all files in one transaction, so readers
-- see either the old data or the new data, never half of each.
DROP SCHEMA IF EXISTS reporting CASCADE;
DROP SCHEMA IF EXISTS mart CASCADE;
DROP SCHEMA IF EXISTS staging CASCADE;
DROP SCHEMA IF EXISTS audit CASCADE;

CREATE SCHEMA audit;      -- what was read, rejected and flagged
CREATE SCHEMA staging;    -- clean rows, same shape as the source files
CREATE SCHEMA mart;       -- star schema that Power BI reads
CREATE SCHEMA reporting;  -- one view per business question

------------------------------------------------------------------------------- audit
CREATE TABLE audit.reject_reason (
    reason_code   text PRIMARY KEY,
    meaning       text NOT NULL,
    what_to_do    text NOT NULL
);

CREATE TABLE audit.file_summary (
    source_file    text PRIMARY KEY,
    rows_read      integer NOT NULL,
    rows_accepted  integer NOT NULL,
    rows_rejected  integer NOT NULL,
    rows_repaired  integer NOT NULL,
    rows_flagged   integer NOT NULL,
    CONSTRAINT every_row_is_accounted_for CHECK (rows_read = rows_accepted + rows_rejected)
);

CREATE TABLE audit.rejected_row (
    source_file    text    NOT NULL REFERENCES audit.file_summary,
    source_row     integer NOT NULL,           -- 1 = first row under the header
    record_key     text    NOT NULL,           -- for example PO2425-00001/2
    parent_key     text,
    reason_code    text    NOT NULL REFERENCES audit.reject_reason,
    reason_detail  text    NOT NULL CHECK (reason_detail <> ''),
    raw_row        jsonb   NOT NULL,
    PRIMARY KEY (source_file, source_row)
);

CREATE TABLE audit.flagged_row (
    source_file     text    NOT NULL REFERENCES audit.file_summary,
    source_row      integer NOT NULL,
    warning_code    text    NOT NULL,
    warning_detail  text    NOT NULL,
    PRIMARY KEY (source_file, source_row, warning_code)
);

------------------------------------------------------------------------------- staging
CREATE TABLE staging.departments (
    department_code  text PRIMARY KEY,
    department_name  text NOT NULL,
    site             text NOT NULL
);

CREATE TABLE staging.vendors (
    vendor_code         text PRIMARY KEY,
    vendor_name         text NOT NULL,
    city                text NOT NULL,
    category            text NOT NULL,
    payment_terms_days  integer NOT NULL,
    is_msme             text NOT NULL,
    onboarded_date      date NOT NULL
);

CREATE TABLE staging.items (
    item_code       text PRIMARY KEY,
    item_name       text NOT NULL,
    category        text NOT NULL,
    unit            text NOT NULL,
    standard_price  numeric(14, 2) NOT NULL CHECK (standard_price > 0)
);

CREATE TABLE staging.purchase_requests (
    request_number   text PRIMARY KEY,
    request_date     date NOT NULL,
    department_code  text REFERENCES staging.departments,
    requested_by     text NOT NULL,
    item_code        text NOT NULL REFERENCES staging.items,
    quantity         integer NOT NULL CHECK (quantity > 0),
    needed_by_date   date NOT NULL,
    status           text NOT NULL
);

CREATE TABLE staging.tenders (
    tender_number        text PRIMARY KEY,
    category             text NOT NULL,
    department_code      text REFERENCES staging.departments,
    request_date         date NOT NULL,
    published_date       date NOT NULL,
    closing_date         date NOT NULL,
    award_date           date,
    awarded_vendor_code  text REFERENCES staging.vendors,
    estimated_value      numeric(14, 2) NOT NULL,
    status               text NOT NULL,
    CHECK (request_date <= published_date AND published_date <= closing_date),
    CHECK (award_date >= closing_date),
    CHECK (status <> 'Awarded' OR (award_date IS NOT NULL AND awarded_vendor_code IS NOT NULL))
);

CREATE TABLE staging.tender_bids (
    bid_number     text PRIMARY KEY,
    tender_number  text NOT NULL REFERENCES staging.tenders,
    vendor_code    text NOT NULL REFERENCES staging.vendors,
    bid_date       date NOT NULL,
    bid_amount     numeric(14, 2) NOT NULL CHECK (bid_amount > 0),
    is_compliant   text NOT NULL
);

CREATE TABLE staging.purchase_orders (
    po_number        text PRIMARY KEY,
    po_date          date NOT NULL,
    vendor_code      text NOT NULL REFERENCES staging.vendors,
    department_code  text REFERENCES staging.departments,
    tender_number    text REFERENCES staging.tenders,
    via_tender       boolean NOT NULL,         -- stays true if the tender record was rejected
    status           text NOT NULL,
    CHECK (via_tender OR tender_number IS NULL)
);

CREATE TABLE staging.purchase_order_lines (
    po_number       text NOT NULL REFERENCES staging.purchase_orders,
    line_number     integer NOT NULL,
    request_number  text REFERENCES staging.purchase_requests,
    item_code       text NOT NULL REFERENCES staging.items,
    quantity        integer NOT NULL CHECK (quantity > 0),
    unit_price      numeric(14, 2) NOT NULL CHECK (unit_price > 0),
    promised_date   date NOT NULL,
    PRIMARY KEY (po_number, line_number)
);

CREATE TABLE staging.deliveries (
    receipt_number     text PRIMARY KEY,
    po_number          text NOT NULL,
    line_number        integer NOT NULL,
    receipt_date       date NOT NULL,
    quantity_received  integer NOT NULL CHECK (quantity_received > 0),
    quantity_rejected  integer NOT NULL CHECK (quantity_rejected BETWEEN 0 AND quantity_received),
    FOREIGN KEY (po_number, line_number) REFERENCES staging.purchase_order_lines
);

CREATE TABLE staging.invoices (
    invoice_number     text PRIMARY KEY,
    vendor_code        text NOT NULL REFERENCES staging.vendors,
    po_number          text NOT NULL,
    line_number        integer NOT NULL,
    invoice_date       date NOT NULL,
    quantity_billed    integer NOT NULL CHECK (quantity_billed > 0),
    unit_price_billed  numeric(14, 2) NOT NULL,
    amount             numeric(14, 2) NOT NULL,
    gst_amount         numeric(14, 2) NOT NULL,
    CHECK (amount = quantity_billed * unit_price_billed),
    FOREIGN KEY (po_number, line_number) REFERENCES staging.purchase_order_lines
);

------------------------------------------------------------------------------- mart
CREATE TABLE mart.report_info (
    as_of_date  date NOT NULL,
    loaded_at   timestamptz NOT NULL DEFAULT now(),
    data_note   text NOT NULL
);

CREATE TABLE mart.dim_date (
    date_key              date PRIMARY KEY,
    month_start           date NOT NULL,
    month_label           text NOT NULL,      -- Apr 2024
    fiscal_year           text NOT NULL,      -- FY2024-25, April to March
    fiscal_quarter        text NOT NULL,      -- FY2024-25 Q1
    fiscal_month_number   integer NOT NULL,   -- April = 1
    month_name            text NOT NULL
);

CREATE TABLE mart.dim_category (
    category_key   integer PRIMARY KEY,
    category_name  text NOT NULL UNIQUE
);

CREATE TABLE mart.dim_vendor (
    vendor_key          integer PRIMARY KEY,  -- 0 = tender not awarded
    vendor_code         text NOT NULL UNIQUE,
    vendor_name         text NOT NULL,
    city                text NOT NULL,
    vendor_category     text NOT NULL,
    payment_terms_days  integer,
    is_msme             boolean
);

CREATE TABLE mart.dim_item (
    item_key       integer PRIMARY KEY,
    item_code      text NOT NULL UNIQUE,
    item_name      text NOT NULL,
    item_category  text NOT NULL,
    unit           text NOT NULL
);

CREATE TABLE mart.dim_department (
    department_key   integer PRIMARY KEY,     -- 0 = unknown
    department_code  text NOT NULL UNIQUE,
    department_name  text NOT NULL,
    site             text NOT NULL,
    department_site  text NOT NULL            -- Maintenance, Hosur
);

-- One row per purchase order line.
CREATE TABLE mart.fact_order_line (
    order_line_key          integer PRIMARY KEY,
    po_number               text NOT NULL,
    line_number             integer NOT NULL,
    tender_number           text,
    order_date              date NOT NULL REFERENCES mart.dim_date,
    promised_date           date NOT NULL REFERENCES mart.dim_date,
    completed_date          date,              -- the day the full quantity had arrived
    vendor_key              integer NOT NULL REFERENCES mart.dim_vendor,
    item_key                integer NOT NULL REFERENCES mart.dim_item,
    category_key            integer NOT NULL REFERENCES mart.dim_category,
    department_key          integer NOT NULL REFERENCES mart.dim_department,
    buying_route            text NOT NULL CHECK (buying_route IN ('Tender', 'Direct')),
    is_cancelled            boolean NOT NULL,
    quantity                integer NOT NULL,
    unit_price              numeric(14, 2) NOT NULL,
    order_amount            numeric(16, 2) NOT NULL,
    received_quantity       integer NOT NULL,
    accepted_quantity       integer NOT NULL,
    has_rejected_receipt    boolean NOT NULL,  -- a delivery record failed cleaning
    delivery_status         text NOT NULL CHECK (delivery_status IN
                                ('On time', 'Late', 'Overdue', 'Not due', 'Unknown', 'Cancelled')),
    days_late               integer CHECK (days_late > 0),
    benchmark_price         numeric(14, 2),    -- empty for cancelled orders
    paid_above_benchmark    numeric(16, 2) NOT NULL CHECK (paid_above_benchmark >= 0),
    UNIQUE (po_number, line_number),
    CHECK ((delivery_status IN ('Late', 'Overdue')) = (days_late IS NOT NULL))
);

-- One row per invoice.
CREATE TABLE mart.fact_invoice (
    invoice_key                 integer PRIMARY KEY,
    invoice_number              text NOT NULL UNIQUE,
    po_number                   text NOT NULL,
    line_number                 integer NOT NULL,
    invoice_date                date NOT NULL REFERENCES mart.dim_date,
    vendor_key                  integer NOT NULL REFERENCES mart.dim_vendor,
    item_key                    integer NOT NULL REFERENCES mart.dim_item,
    category_key                integer NOT NULL REFERENCES mart.dim_category,
    department_key              integer NOT NULL REFERENCES mart.dim_department,
    quantity_billed             integer NOT NULL,
    unit_price_billed           numeric(14, 2) NOT NULL,
    order_unit_price            numeric(14, 2) NOT NULL,
    invoice_amount              numeric(16, 2) NOT NULL,
    gst_amount                  numeric(16, 2) NOT NULL,
    price_overbilled_amount     numeric(16, 2) NOT NULL,
    quantity_overbilled_amount  numeric(16, 2) NOT NULL
);

-- One row per tender. Stage days are filled only when an order followed.
CREATE TABLE mart.fact_tender (
    tender_key        integer PRIMARY KEY,
    tender_number     text NOT NULL UNIQUE,
    category_key      integer NOT NULL REFERENCES mart.dim_category,
    department_key    integer NOT NULL REFERENCES mart.dim_department,
    vendor_key        integer NOT NULL REFERENCES mart.dim_vendor,
    tender_status     text NOT NULL,
    request_date      date NOT NULL,
    published_date    date NOT NULL REFERENCES mart.dim_date,
    closing_date      date NOT NULL,
    award_date        date,
    order_date        date,
    bids_received     integer NOT NULL,
    bid_band          text NOT NULL,
    estimated_value   numeric(16, 2) NOT NULL,
    awarded_amount    numeric(16, 2),
    is_completed      boolean NOT NULL,
    preparation_days  integer,
    bidding_days      integer,
    evaluation_days   integer,
    ordering_days     integer,
    cycle_days        integer,
    CHECK (is_completed = (cycle_days IS NOT NULL)),
    CHECK (cycle_days = preparation_days + bidding_days + evaluation_days + ordering_days)
);
