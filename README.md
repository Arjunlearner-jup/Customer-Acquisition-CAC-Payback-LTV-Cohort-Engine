# Customer Acquisition, CAC Payback & LTV Cohort Engine

This project processes the Online Retail II transaction files to create customer acquisition, cohort retention, customer acquisition cost (CAC), CAC payback, and lifetime value (LTV) reporting.

It generates:

- A MySQL reporting star schema
- Cohort retention and cumulative LTV metrics
- CAC and payback status by acquisition channel
- An executive PDF report
- A Power BI PBIP project scaffold
- A CSV containing quarantined input rows

> **Data and modeling limitations:** The source dataset is retail transaction data, not a customer-acquisition or marketing-spend dataset. Acquisition channels, marketing spend, CAC, and gross-margin assumptions are deterministic simulations. Results are for portfolio demonstration and scenario analysis, not real financial or acquisition reporting.

## Project structure

```text
.
├── main.py                         # Pipeline entry point
├── config.py                       # Paths, MySQL settings, and modeling assumptions
├── requirements.txt                # Python dependencies
├── schema.sql                      # MySQL dimensions, facts, views, and audit tables
├── data/
│   ├── online_retail_II_2009_2010.csv
│   ├── online_retail_II_2010_2011.csv
│   └── quarantine_rows.csv         # Generated rejected-row report
├── src/
│   ├── ingest.py                   # Read and validate source transactions
│   ├── enrich_cohorts.py           # Build cohort, CAC, payback, and LTV data
│   ├── load_mysql.py               # Create and load the MySQL reporting schema
│   ├── report.py                   # Generate the executive PDF report
│   └── scaffold_pbip.py            # Generate the Power BI PBIP scaffold
├── outputs/
│   └── cohort_cac_ltv_pack.pdf     # Generated PDF report
└── pbip/
    ├── cohort_cac_ltv_engine.pbip
    ├── cohort_cac_ltv_engine.SemanticModel/
    └── cohort_cac_ltv_engine.Report/
```

Generated files and directories may not exist until the corresponding pipeline stage or script has run.

## Requirements

- Python 3.10 or later
- MySQL Server 8.0 or later
- Power BI Desktop for the optional `.pbip` project

## Set up Python

From the project directory in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python --version
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

Confirm that `python --version` reports Python 3.10 or later.

If virtual-environment activation is blocked by local PowerShell policy, run Python through the environment executable:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

## MySQL environment variables

The application reads MySQL settings from environment variables:

| Variable | Default | Description |
|---|---|---|
| `MYSQL_HOST` | `localhost` | MySQL server host |
| `MYSQL_PORT` | `3306` | MySQL server port |
| `MYSQL_USER` | `root` | MySQL username |
| `MYSQL_PASSWORD` | `arjun123` | MySQL password |
| `MYSQL_DATABASE` | `cohort_cac_ltv_engine` | Database name |

Set variables in the current PowerShell session before running the pipeline:

```powershell
$env:MYSQL_HOST = "localhost"
$env:MYSQL_PORT = "3306"
$env:MYSQL_USER = "root"
$env:MYSQL_PASSWORD = "your-local-password"
$env:MYSQL_DATABASE = "cohort_cac_ltv_engine"
```

Environment variables apply only to the current PowerShell session. Set them again in each new session and replace the example password with the password configured on your local MySQL server.

Do not commit real passwords or share them in logs. The password and other MySQL values in `config.py` are fallbacks, but the environment variables override them.

## Execution sequence

The pipeline executes in this order:

1. **`main.py`** parses command-line options and starts the pipeline.
2. **`src/ingest.py`** reads and validates both source CSV files, removes credit/cancelled and invalid rows, and writes a quarantine report.
3. **`src/enrich_cohorts.py`** groups positive transactions by customer and month, assigns deterministic acquisition channels, and builds:
   - Customer and cohort dimensions
   - Monthly cohort retention
   - Cumulative revenue and gross profit
   - CAC and marketing spend
   - CAC payback periods
   - LTV and LTV:CAC curves
4. **`src/load_mysql.py`** creates the database if needed, initializes missing or requested schema objects, truncates/reloads the reporting tables, and creates a pipeline-run record.
5. **`src/report.py`** generates the executive PDF report.
6. **`src/scaffold_pbip.py`** generates the Power BI project only when not skipped.

## Run the pipeline

With MySQL running and the environment variables configured:

```powershell
python main.py
```

Command-line options:

```text
--init-schema    Re-run schema.sql before loading MySQL
--skip-mysql     Skip MySQL loading
--skip-report    Skip PDF generation
--skip-pbip      Skip Power BI PBIP scaffolding
```

Examples:

```powershell
# Run the full pipeline
python main.py

# Calculate and generate reports without MySQL
python main.py --skip-mysql

# Force schema recreation and load MySQL
python main.py --init-schema

# Run MySQL loading and PDF generation, but skip PBIP scaffolding
python main.py --skip-pbip
```

## Individual scripts

Each source module can also be executed directly:

```powershell
# Inspect ingestion results and write the quarantine CSV
python src\ingest.py

# Load the enriched results into MySQL
python src\load_mysql.py

# Generate the executive PDF
python src\report.py

# Generate/update the Power BI project
python src\scaffold_pbip.py
```

Running `src/load_mysql.py` directly passes `init_schema=True`, so it recreates the configured MySQL schema.

## MySQL schema

`schema.sql` creates:

### Dimensions

- `dim_date`
- `dim_channel`
- `dim_customer`

### Facts

- `fact_cohort_metrics`
- `fact_cac_payback`
- `fact_ltv_curves`

### Audit and quarantine

- `quarantine_rows`
- `pipeline_run_log`

### Reporting views

- `vw_cac_payback_summary`
- `vw_cohort_retention_ltv`
- `vw_channel_unit_economics`

The normal MySQL load truncates the fact and dimension tables before reloading them. `--init-schema` or a missing required table additionally drops and recreates the schema objects. Back up database objects you need before recreating or refreshing the database.

## Generated outputs

| Output | Location |
|---|---|
| Quarantine report | `data/quarantine_rows.csv` |
| Executive PDF | `outputs/cohort_cac_ltv_pack.pdf` |
| Power BI PBIP entry point | `pbip/cohort_cac_ltv_engine.pbip` |
| Power BI semantic model | `pbip/cohort_cac_ltv_engine.SemanticModel/` |
| Power BI report scaffold | `pbip/cohort_cac_ltv_engine.Report/` |

Open the generated `.pbip` file in Power BI Desktop. Verify or configure the MySQL server and database values in the imported semantic model.

## Modeling assumptions

The following settings are defined in `config.py`:

| Setting | Default |
|---|---|
| Snapshot date | December 10, 2011 |
| Gross-margin rate | 42% |
| Target CAC payback period | 6 months |
| Healthy LTV:CAC ratio | 3.0x |
| Cohort horizon months | 0, 1, 3, 6, 12 |
| Random seed | 42 |

Acquisition-channel shares, approximate CAC values, and monthly base spend values are also configured in `config.py`. Because these values are simulated rather than sourced from real campaign data, channel and payback results should not be interpreted as actual marketing performance.
