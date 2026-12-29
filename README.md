# Procurement spend analytics

Shows a purchasing team where the money goes, which vendors deliver late, where the same item is
bought at different prices, and how long tenders take.

**All data is generated.** The findings are examples, not facts about a real company.

**Tools:** Python, pandas, PostgreSQL, SQL, Power BI, DAX, Excel

## Start here

| To see | Open |
|---|---|
| The one-page result | [reports/findings.md](reports/findings.md) |
| The questions, and each measure in plain words | [docs/business_questions.md](docs/business_questions.md) |
| How to finish the Power BI report | [docs/power_bi_guide.md](docs/power_bi_guide.md) |
| Rejected rows with reasons, ready to filter | [reports/rejected_rows.xlsx](reports/rejected_rows.xlsx) |

## Run it

On Windows, in PowerShell, from this folder:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1   # once; downloads about 400 MB
.\.venv\Scripts\procurement run                              # about 20 seconds
```

Setup needs no admin rights and installs no Windows service. Python and PostgreSQL stay inside this
folder, and PostgreSQL uses port 5433, so it does not clash with one you already have.

After a restart, start the database again. Stop it when you are done:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\db.ps1 start
powershell -ExecutionPolicy Bypass -File scripts\db.ps1 stop
```

| Command | What it does |
|---|---|
| `procurement run` | All steps below, in order |
| `procurement generate` | Writes the source files to `data/raw` |
| `procurement load` | Cleans and loads them, then checks the totals |
| `procurement report` | Writes the findings and the workbook |
| `procurement check-powerbi FILE` | Compares Power BI totals with SQL, to the paisa |

## How it works

```mermaid
flowchart LR
    A[10 source files<br>67,696 rows] --> B[Clean and check<br>pandas]
    B -->|rejected, with a reason| C[(audit)]
    B -->|accepted| D[(staging)]
    D --> E[(mart<br>star schema)]
    C --> E
    E --> F[(reporting<br>SQL views)]
    E --> G[Power BI model]
    F --> H[Findings]
```

1. **Generate.** Two years of requests, tenders, orders, deliveries and invoices are simulated. Then
   1,123 rows get realistic errors: blanks, repeats, impossible dates, slipped decimal points. Each
   one is written to an answer key that only the tests read.
2. **Clean.** Date formats, stray spaces and `₹1,20,500.00` are repaired. Anything that would need a
   guess is rejected with a reason. Rows are never dropped silently: rows read always equals accepted
   plus rejected, and the database enforces it.
3. **Load.** Everything is replaced in one transaction. If any step fails, the old data stays.
4. **Check.** Spend, invoice and row totals are worked out a second time in pandas, straight from the
   clean rows. The load reports failure if any total differs.

### Star schema

```mermaid
erDiagram
    dim_vendor ||--o{ fact_order_line : ""
    dim_item ||--o{ fact_order_line : ""
    dim_category ||--o{ fact_order_line : ""
    dim_department ||--o{ fact_order_line : ""
    dim_date ||--o{ fact_order_line : "order date, promised date"
    dim_vendor ||--o{ fact_invoice : ""
    dim_item ||--o{ fact_invoice : ""
    dim_category ||--o{ fact_invoice : ""
    dim_department ||--o{ fact_invoice : ""
    dim_date ||--o{ fact_invoice : "invoice date"
    dim_vendor ||--o{ fact_tender : ""
    dim_category ||--o{ fact_tender : ""
    dim_department ||--o{ fact_tender : ""
    dim_date ||--o{ fact_tender : "publish date"
```

### Choices worth knowing

- **A rejected delivery record is not a late delivery.** Those lines are marked *Unknown* and left out
  of the late rate, so vendors are not blamed for our bad records.
- **Prices are compared within one quarter**, so inflation does not look like a bad purchase.
- **When a number is used twice for different records, the first is kept** and the second is rejected
  for someone to look at. The data cannot say which one is right.
- **Money is stored as whole paise in Python and as exact decimals in PostgreSQL**, so totals can be
  compared exactly, not roughly.

## Tests

```powershell
.\.venv\Scripts\pytest          # everything, about a minute
.\.venv\Scripts\ruff check .
```

The tests check that every injected error is caught and no good row is rejected, that the business
rules give known answers on small hand-made cases in a real PostgreSQL, and that the Power BI files
only use columns that exist. They use a separate database, `procurement_test`.

## Folders

| Folder | Holds |
|---|---|
| `src/procurement` | Python: generate, clean, load, check, report |
| `sql` | Tables, star schema build, reporting views |
| `powerbi` | Power BI project (model and measures as text) |
| `scripts` | Setup, and starting or stopping the database |
| `tests` | Automated tests |
