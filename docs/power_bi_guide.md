# Finish the Power BI report

The model, its 35 measures and four titled pages are ready. You connect the data and place the
visuals.

## 1. Open and connect

1. Install Power BI Desktop, a free download:
   `winget install --id Microsoft.PowerBI --exact`
2. Start the database: `powershell -ExecutionPolicy Bypass -File scripts\db.ps1 start`
3. Open `powerbi\Procurement.pbip`. If Power BI does not open it, turn on *Power BI Project (.pbip)
   save option* and *Store reports using enhanced metadata format (PBIR)* under **File > Options and
   settings > Options > Preview features**, then restart it.
4. Select **Refresh**. When asked to sign in, choose the **Database** tab:
   - User name: `procurement_report`
   - Password: the `PROCUREMENT_REPORT_PASSWORD` value in the `.env` file
5. If Power BI says the connection is not encrypted, select **OK**. The database only accepts
   connections from this computer.

## 2. Check the totals first

1. Open **DAX query view** and paste in the contents of `powerbi\control_totals.dax`. Select **Run**.
2. Copy the whole result with its headers and paste it into a text file, such as `totals.txt`.
3. Run `.\.venv\Scripts\procurement check-powerbi totals.txt`

It should say `Power BI against SQL: all 132 totals match exactly.` If not, it lists each difference.
Then tick the first box in `PROJECT_PLAN.md`.

## 3. Place the visuals

Put the slicers in the same place on every page: `Date[Fiscal Year]`, `Category[Category]` and
`Department[Site]`. In the fiscal year slicer, filter out FY2026-27. It exists only because some
deliveries are promised after the cut-off.

### Spend overview: where does the money go?

| Visual | Fields |
|---|---|
| Cards | `Spend`, `Order Count`, `Tender Spend Share`, `Total Overbilled` |
| Column chart | `Date[Month]` by `Spend` |
| Bar chart | `Category[Category]` by `Spend` |
| Bar chart, top 10 by `Spend` | `Vendor[Vendor Name]` by `Spend` |
| Table | `Department[Department and Site]`, `Spend`, `Spend Growth` |

### Vendor performance: which vendors deliver late?

| Visual | Fields |
|---|---|
| Cards | `Late Rate`, `Average Days Late`, `Late Line Count` |
| Scatter chart | X `Spend`, Y `Late Rate`, details `Vendor[Vendor Name]`. The top right is where to act |
| Line chart | `Date[Month]` by `Late Rate by Promised Date` |
| Table | `Vendor[Vendor Name]`, `Judged Line Count`, `Late Rate`, `Average Days Late`, `Spend` |

On the scatter chart and table, filter to `Judged Line Count` of at least 100. A vendor with six
deliveries can look very good or very bad by chance.

### Price differences: where do we pay different prices for the same item?

| Visual | Fields |
|---|---|
| Cards | `Paid Above Benchmark`, `Paid Above Benchmark Share` |
| Bar chart, top 10 | `Item[Item Name]` by `Paid Above Benchmark` |
| Bar chart | `Department[Department and Site]` by `Paid Above Benchmark Share`, legend `Order Line[Buying Route]` |
| Table | `Item[Item Name]`, `Vendors Used`, `Lowest Price`, `Highest Price`, `Price Spread`, `Paid Above Benchmark` |

### Tender cycle time: how long do tenders take, and which stage is slowest?

| Visual | Fields |
|---|---|
| Cards | `Average Cycle Days`, `Completed Tender Count`, `Award Against Estimate` |
| Stacked bar chart | `Category[Category]` by `Average Preparation Days`, `Average Bidding Days`, `Average Evaluation Days`, `Average Ordering Days` |
| Column chart | `Tender[Bid Band]` by `Award Against Estimate` |
| Table | `Tender[Tender Number]`, `Vendor[Vendor Name]`, `Tender[Bids Received]`, `Tender[Cycle Days]` |

Tenders are dated by publish date. The last few months look fast because slower tenders from those
months are not finished yet, so do not read that as an improvement.

## 4. Compare with these numbers

With no slicer set, the cards should show:

| Measure | Value |
|---|---|
| Spend | ₹1,011,109,197 (₹101.1 crore) |
| Order Count | 5,635 |
| Late Rate | 25.6% |
| Paid Above Benchmark | ₹33,081,655 |
| Total Overbilled | ₹3,833,863 |
| Average Cycle Days | 55.3 |

## Questions you may be asked about the DAX

- **Why `CALCULATE` in `Spend`?** It changes the filter: cancelled orders are taken out before adding
  up, whatever the visual shows.
- **Why `USERELATIONSHIP`?** An order line has two dates. The order date is the active link, used for
  spend. `Late Rate by Promised Date` switches to the promised date for that one measure.
- **Why are there no averages in the control totals?** If the sums and counts match, every ratio made
  from them matches too.
