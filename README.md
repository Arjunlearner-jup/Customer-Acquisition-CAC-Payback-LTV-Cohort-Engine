# Customer Acquisition, CAC Payback & LTV Cohort Engine

An end-to-end retail cohort analytics engine that ingests historical transaction data, calculates customer acquisition cohorts, estimates CAC payback, builds LTV curves, loads a MySQL star schema, produces an executive PDF, and scaffolds a Power BI Project (`.pbip`) report.

## What It Does

The pipeline performs five main stages:

1. **Ingest** raw retail CSV files and quarantine invalid rows.
2. **Enrich** customers, cohorts, acquisition channels, CAC, payback, retention, and LTV metrics.
3. **Load** dimensions, facts, quarantine records, and run audit data into MySQL.
4. **Report** executive metrics in a PDF document.
5. **Scaffold** a Power BI semantic model and report project.

The standard snapshot date is **December 10, 2011**, and the model assumes a **42% gross margin**.

## Project Structure

```text
.
|-- main.py
|-- config.py
|-- schema.sql
|-- README.md
|-- data/
|   |-- online_retail_II_2009_2010.csv
|   |-- online_retail_II_2010_2011.csv
|   `-- quarantine_rows.csv
|-- src/
|   |-- ingest.py
|   |-- enrich_cohorts.py
|   |-- load_mysql.py
|   |-- report.py
|   `-- scaffold_pbip.py
|-- outputs/
|   `-- cohort_cac_ltv_pack.pdf
`-- pbip/
    |-- cohort_cac_ltv_engine.pbip
    |-- cohort_cac_ltv_engine.Report/
    `-- cohort_cac_ltv_engine.SemanticModel/
```

## Requirements

- Python 3.10 or newer
- MySQL 8.x or compatible server
- Power BI Desktop for opening and refreshing the generated `.pbip` project
- Python packages:
  - `pandas`
  - `numpy`
  - `sqlalchemy`
  - `pymysql`
  - `fpdf`

Install the Python dependencies with:

```powershell
py -m pip install pandas numpy sqlalchemy pymysql fpdf
```

## Configuration

Project paths and execution settings are in [config.py](config.py).

The MySQL connection defaults are:

```text
Host: localhost
Port: 3306
User: root
Database: cohort_cac_ltv_engine
```

Override the database settings with environment variables:

```powershell
$env:MYSQL_HOST = "localhost"
$env:MYSQL_PORT = "3306"
$env:MYSQL_USER = "root"
$env:MYSQL_PASSWORD = "your-password"
$env:MYSQL_DATABASE = "cohort_cac_ltv_engine"
```

The default password in `config.py` should be changed to a secret supplied through an environment variable rather than committed to source control.

## Input Data

The pipeline reads two raw retail datasets:

- `data/online_retail_II_2009_2010.csv`
- `data/online_retail_II_2010_2011.csv`

Expected source columns:

| Column | Description |
|---|---|
| `Invoice` / `InvoiceNo` | Invoice identifier |
| `StockCode` | Product or stock code |
| `Description` | Product description |
| `Quantity` | Purchased quantity |
| `InvoiceDate` | Invoice timestamp |
| `Price` / `UnitPrice` | Unit price |
| `Customer ID` / `CustomerID` | Customer identifier |
| `Country` | Customer country |

Invalid rows are written to `data/quarantine_rows.csv`. Quarantine reasons include missing or invalid invoices and dates, cancelled invoices, non-positive quantities or prices, and missing customer IDs.

## Running the Pipeline

Run all stages from the project directory:

```powershell
py main.py
```

The pipeline automatically creates required directories and uses these stages:

```text
1. Ingest raw retail data
2. Enrich cohort, acquisition, CAC, payback, and LTV data
3. Load the MySQL star schema
4. Generate the executive PDF
5. Scaffold the Power BI project
```

### Command-Line Options

```powershell
py main.py --init-schema
py main.py --skip-mysql
py main.py --skip-report
py main.py --skip-pbip
```

| Option | Purpose |
|---|---|
| `--init-schema` | Recreate and reinitialize the MySQL schema before loading |
| `--skip-mysql` | Skip MySQL loading |
| `--skip-report` | Skip PDF generation |
| `--skip-pbip` | Skip Power BI project scaffolding |

You can also run individual modules:

```powershell
py src/ingest.py
py src/enrich_cohorts.py
py src/load_mysql.py
py src/report.py
py src/scaffold_pbip.py
```

## Data Model

### Dimensions

- `dim_date`
- `dim_channel`
- `dim_customer`

### Fact Tables

- `fact_cohort_metrics` - monthly cohort size, activity, retention, and cumulative metrics
- `fact_cac_payback` - acquired customers, marketing spend, CAC, payback, and LTV:CAC
- `fact_ltv_curves` - customer retention and economic curves at 0, 1, 3, 6, and 12-month horizons

### Supporting Tables

- `quarantine_rows`
- `pipeline_run_log`

### Analytical Views

- `vw_cac_payback_summary`
- `vw_cohort_retention_ltv`
- `vw_channel_unit_economics`

The complete MySQL schema and analytical views are defined in [schema.sql](schema.sql).

## Modeling Rules

- Customers are assigned to acquisition channels deterministically using configured acquisition shares.
- Cohort month is the customer's first valid purchase month.
- Gross profit is calculated as **42% of revenue**.
- Retention is the proportion of each cohort active in a period.
- Payback is estimated from cumulative cohort gross profit versus marketing spend.
- Configured target payback is **6 months**.
- LTV:CAC thresholds and healthy ratios are managed in [config.py](config.py).

## Outputs

### Executive PDF

The generated report is written to:

```text
outputs/cohort_cac_ltv_pack.pdf
```

It contains acquisition KPIs, channel CAC and payback metrics, quarantine totals, and LTV horizon milestones.

### MySQL

Loading recreates the fact and dimension rows for the current run and records:

- raw row count
- clean row count
- quarantined row count
- cohort count
- run start and completion times
- status

The database loader truncates the transaction tables during each run. Re-run the pipeline to refresh the data model.

### Power BI

The scaffolded project is located in `pbip/`:

```text
pbip/cohort_cac_ltv_engine.pbip
```

Open the `.pbip` file in Power BI Desktop. The semantic model uses MySQL parameters for:

- `MySQLServer`
- `MySQLDatabase`

The generated report includes:

1. Executive Acquisition & CAC Overview
2. Cohort Retention & Payback Matrix
3. Channel LTV Curves & Unit Economics
