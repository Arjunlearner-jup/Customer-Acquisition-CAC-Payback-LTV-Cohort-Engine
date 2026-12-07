---
output:
  pdf_document: default
  html_document: default
---
![Automated Cash-Flow, AR Aging & Payout Reconciliation](assets/banner.svg)

This project converts Online Retail II transaction files into:

- Accounts receivable and aging analysis
- Cash-flow forecasts
- Weekly processor payout reconciliation
- A MySQL reporting star schema
- An executive PDF report
- A Power BI PBIP scaffold

> Payment status, processor fees, foreign exchange adjustments, and payout outcomes are deterministic simulations based on the source retail transactions. They are not actual customer payments or bank settlement records.

## Requirements

- Python 3.10 or later
- MySQL 8.0 or later
- Power BI Desktop for the optional PBIP output

Install Python dependencies:

```powershell
python -m pip install pandas numpy SQLAlchemy PyMySQL fpdf2
```

## Project Structure

```text
main.py                         Pipeline entry point
config.py                       Paths and simulation settings
schema.sql                      MySQL tables, indexes, and views
src/
  ingest.py                     CSV extraction, cleaning, and quarantine
  enrich_finance.py             Invoice, AR aging, DSO, and cash-flow modeling
  reconcile_payouts.py          Weekly payout batch reconciliation
  load_mysql.py                 MySQL database loading
  report.py                     Executive PDF report generation
  scaffold_pbip.py              Power BI PBIP project generation
data/
  online_retail_II_2009_2010.csv
  online_retail_II_2010_2011.csv
outputs/
  cashflow_recon_pack.pdf
```

## Configuration

MySQL connection values can be set with environment variables:

| Variable | Default |
|---|---|
| `MYSQL_HOST` | `localhost` |
| `MYSQL_PORT` | `3306` |
| `MYSQL_USER` | `root` |
| `MYSQL_PASSWORD` | `arjun123` |
| `MYSQL_DATABASE` | `cashflow_ar_payout_engine` |

PowerShell example:

```powershell
$env:MYSQL_HOST = "localhost"
$env:MYSQL_PORT = "3306"
$env:MYSQL_USER = "root"
$env:MYSQL_PASSWORD = "your-local-password"
$env:MYSQL_DATABASE = "cashflow_ar_payout_engine"
```

Avoid committing real database passwords. Modeling settings such as the snapshot date, payment terms, settlement probability, payout tolerance, and random seed are in `config.py`.

## Running the Pipeline

Initialize or intentionally rebuild the MySQL schema and run every stage:

```powershell
python main.py --init-schema
```

Run with the existing MySQL tables:

```powershell
python main.py
```

Available options:

```text
--init-schema   Recreate MySQL tables and views
--skip-mysql    Skip MySQL loading
--skip-report   Skip PDF generation
--skip-pbip     Skip Power BI PBIP scaffolding
```

Example without the database and PBIP stages:

```powershell
python main.py --skip-mysql --skip-pbip
```

## ETL Pipeline

### 1. Extract

`src/ingest.py` reads the two source CSV files, normalizes their headers, and combines all transaction lines.

### 2. Transform

The ingestion stage validates invoice IDs, customer IDs, countries, dates, quantities, and prices. Invalid rows are written to `data/quarantine_rows.csv`.

The enrichment stage:

- Aggregates line items into invoices
- Applies payment terms by country
- Calculates invoice due dates and open balances
- Assigns aging buckets and DSO values
- Creates expected and simulated actual cash flows

The payout reconciliation stage groups paid or partially paid invoices into Monday-start weekly payout batches and calculates processor fees and bank settlement variance.

### 3. Load

`src/load_mysql.py` creates or uses the configured database and refreshes these tables:

- `dim_date`
- `dim_customer`
- `fact_ar_invoices`
- `fact_cashflow_forecast`
- `fact_payout_reconciliation`
- `quarantine_rows`
- `pipeline_run_log`

It also supports reporting views defined in `schema.sql`:

- `vw_ar_aging_summary`
- `vw_weekly_cashflow_summary`
- `vw_reconciliation_exceptions`

## Generated Outputs

- `data/quarantine_rows.csv` - rejected source rows and validation reasons
- `outputs/cashflow_recon_pack.pdf` - executive AR, cash-flow, and payout report
- `pbip/cashflow_ar_payout_engine.pbip` - Power BI project entry point
- `pbip/cashflow_ar_payout_engine.SemanticModel/` - generated semantic model
- `pbip/cashflow_ar_payout_engine.Report/` - generated report structure

## Data Limitations

The source files contain retail transaction lines, not payment receipts, processor settlements, bank statements, or customer-specific credit terms. Currency is not supplied, so amounts are treated as a common simulated currency.

The fixed snapshot date is December 10, 2011. Results should therefore be used for pipeline demonstration and scenario analysis rather than accounting reconciliation or live financial reporting.
