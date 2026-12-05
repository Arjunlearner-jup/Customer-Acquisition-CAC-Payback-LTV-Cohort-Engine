from __future__ import annotations

from datetime import date
import os
from pathlib import Path

# Base paths
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
SRC_DIR = BASE_DIR / "src"
OUTPUT_DIR = BASE_DIR / "outputs"
PBIP_DIR = BASE_DIR / "pbip"

# Source CSV files in data/
INPUT_FILES = [
    DATA_DIR / "online_retail_II_2009_2010.csv",
    DATA_DIR / "online_retail_II_2010_2011.csv",
]

# Quarantine, report, and PBIP outputs
QUARANTINE_CSV_PATH = DATA_DIR / "quarantine_rows.csv"
PDF_REPORT_PATH = OUTPUT_DIR / "cohort_cac_ltv_pack.pdf"
SCHEMA_SQL_PATH = BASE_DIR / "schema.sql"
PBIP_PROJECT_NAME = "cohort_cac_ltv_engine"

# MySQL connection settings
MYSQL_HOST = os.getenv("MYSQL_HOST", "localhost")
MYSQL_PORT = int(os.getenv("MYSQL_PORT", "3306"))
MYSQL_USER = os.getenv("MYSQL_USER", "root")
MYSQL_PASSWORD = os.getenv("MYSQL_PASSWORD", "arjun123")
MYSQL_DATABASE = os.getenv("MYSQL_DATABASE", "cohort_cac_ltv_engine")

SQLALCHEMY_DATABASE_URL = (
    f"mysql+pymysql://{MYSQL_USER}:{MYSQL_PASSWORD}@{MYSQL_HOST}:{MYSQL_PORT}/{MYSQL_DATABASE}"
    "?charset=utf8mb4"
)

# Cohort, CAC, Payback & LTV modeling rules
SNAPSHOT_DATE = date(2011, 12, 10)
GROSS_MARGIN_RATE = 0.42  # 42% gross margin used for contribution margin & CAC payback
TARGET_PAYBACK_MONTHS = 6
HEALTHY_LTV_CAC_RATIO = 3.0
RANDOM_SEED = 42

# Acquisition channels: (channel_name, acquisition_share, avg_cac_per_customer, monthly_base_spend)
CHANNEL_PROFILES: list[tuple[str, float, float, float]] = [
    ("Organic Search & Direct", 0.34, 14.00, 1200.00),
    ("Paid Search", 0.24, 38.00, 3400.00),
    ("Paid Social", 0.20, 42.00, 3100.00),
    ("Email & CRM", 0.14, 10.00, 900.00),
    ("Referral & Partner", 0.08, 18.00, 1100.00),
]

COHORT_HORIZON_MONTHS = [0, 1, 3, 6, 12]


def ensure_directories() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    PBIP_DIR.mkdir(parents=True, exist_ok=True)