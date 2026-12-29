# Business questions and measure definitions

> All data in this project is generated. The findings are examples, not facts about a real company.

Everything is reported **as of 31 March 2026**, the last day in the data. The data covers two Indian
fiscal years (April to March): FY2024-25 and FY2025-26. Amounts are in rupees and **exclude GST**
unless a name says otherwise.

## The questions

| # | Question | Who asks it | Report page | SQL view |
|---|---|---|---|---|
| 1 | Where does the money go? | Head of purchasing | Spend overview | `reporting.v_spend_by_vendor`, `v_spend_by_category`, `v_spend_by_department`, `v_spend_by_month` |
| 2 | Which vendors deliver late? | Purchase officers | Vendor performance | `reporting.v_vendor_performance`, `v_delivery_by_month` |
| 3 | Where do we pay different prices for the same item? | Category buyers | Price differences | `reporting.v_price_difference_by_item`, `v_price_difference_by_vendor` |
| 4 | How long do tenders take, and which stage is slowest? | Tender committee | Tender cycle time | `reporting.v_tender_stage_by_category`, `v_tender_by_bid_count` |
| 5 | Are we billed for more than we ordered or received? | Accounts payable | Spend overview (card) | `reporting.v_invoice_exceptions` |

## The measures

### Spend
- **Spend**: quantity × unit price on every order line that was not cancelled. This is money
  *committed*, counted on the order date.
- **Invoiced amount**: what vendors have billed so far. It is lower than spend because some goods have
  not arrived or been billed yet.
- **Vendor share**: a vendor's spend divided by total spend.

### Delivery
Each order line gets exactly one delivery status:

| Status | Meaning |
|---|---|
| On time | The full quantity arrived on or before the promised date |
| Late | The full quantity arrived after the promised date |
| Overdue | The promised date has passed and some quantity is still missing |
| Not due | Not fully received yet, but the promised date has not passed |
| Unknown | A delivery record for this line was rejected during cleaning, so we cannot judge it |
| Cancelled | The order was cancelled |

- **Late rate**: (Late + Overdue) ÷ (On time + Late + Overdue). *Not due*, *Unknown* and *Cancelled*
  lines are left out. Counting *Unknown* as late would blame vendors for our own bad records.
- **Average days late**: average days past the promised date, over *Late* and *Overdue* lines. For
  *Overdue* lines the days run up to 31 March 2026.

### Price differences
- **Benchmark price**: the median price paid for the same item in the same fiscal quarter. Comparing
  inside one quarter stops normal inflation from looking like a bad purchase. With an even number of
  purchases it is the lower of the two middle prices, so it is always a price really paid.
- **Paid above benchmark**: (unit price − benchmark) × quantity, for lines priced above the benchmark.
  Lines below the benchmark count as zero. An item bought only once in a quarter has nothing to be
  compared with, so it also counts as zero.
- This is an **upper limit on savings, not a forecast**. Urgent need, freight or small quantities can
  justify a higher price.

### Tender cycle time
Measured on tenders that were awarded and led to an order:

| Stage | From | To |
|---|---|---|
| Preparation | Purchase request | Tender published |
| Bidding | Tender published | Bids close |
| Evaluation | Bids close | Tender awarded |
| Ordering | Tender awarded | Order issued |

- **Cycle time**: purchase request to order issued, in calendar days. The four stages add up to it.
- **Award against estimate**: (awarded amount − estimated value) ÷ estimated value.

### Invoice checks
- **Price overbilling**: (billed price − order price) × billed quantity, where the billed price is higher.
- **Quantity overbilling**: billed quantity above the quantity accepted, at the order price. It is
  usually the same delivery billed twice. Lines with a rejected delivery record are left out.
