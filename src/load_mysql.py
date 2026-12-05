from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

import config
from src.enrich_cohorts import EnrichCohortsResult, run_enrich_cohorts
from src.ingest import IngestResult, run_ingest


@dataclass
class LoadMySQLResult:
    run_id: int | None
    cohorts_processed: int
    quarantine_rows_loaded: int


REQUIRED_TABLES: list[str] = [
    "dim_date",
    "dim_channel",
    "dim_customer",
    "fact_cohort_metrics",
    "fact_cac_payback",
    "fact_ltv_curves",
    "quarantine_rows",
    "pipeline_run_log",
]


def get_mysql_engine(create_db_if_missing: bool = True) -> Engine:
    if create_db_if_missing:
        server_url = (
            f"mysql+pymysql://{config.MYSQL_USER}:{config.MYSQL_PASSWORD}"
            f"@{config.MYSQL_HOST}:{config.MYSQL_PORT}/?charset=utf8mb4"
        )
        server_engine = create_engine(server_url, pool_pre_ping=True)
        with server_engine.begin() as conn:
            conn.execute(
                text(
                    f"CREATE DATABASE IF NOT EXISTS `{config.MYSQL_DATABASE}` "
                    "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
            )
        server_engine.dispose()

    return create_engine(config.SQLALCHEMY_DATABASE_URL, pool_pre_ping=True)


def _tables_exist(engine: Engine, required_tables: list[str]) -> bool:
    placeholders = ", ".join(f":t{i}" for i in range(len(required_tables)))
    params: dict[str, Any] = {f"t{i}": name for i, name in enumerate(required_tables)}
    params["db"] = config.MYSQL_DATABASE
    sql = text(
        f"""
        SELECT COUNT(*)
        FROM information_schema.tables
        WHERE table_schema = :db
          AND table_name IN ({placeholders})
        """
    )
    with engine.connect() as conn:
        found = conn.execute(sql, params).scalar() or 0
    return int(found) == len(required_tables)


def ensure_schema(engine: Engine) -> None:
    if not config.SCHEMA_SQL_PATH.exists():
        raise FileNotFoundError(f"schema.sql not found at {config.SCHEMA_SQL_PATH}")

    sql_text = config.SCHEMA_SQL_PATH.read_text(encoding="utf-8-sig")
    statements = [stmt.strip() for stmt in sql_text.split(";") if stmt.strip()]

    with engine.begin() as conn:
        for stmt in statements:
            upper = stmt.lstrip().upper()
            if upper.startswith("CREATE DATABASE") or upper.startswith("USE "):
                continue
            conn.execute(text(stmt))


def _prepare_df(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=columns)
    out = df.copy()
    for col in columns:
        if col not in out.columns:
            out[col] = None
    out = out[columns]
    return out.astype(object).where(pd.notna(out), None)


def _insert_dataframe(conn: Any, table_name: str, df: pd.DataFrame, columns: list[str]) -> int:
    prepared = _prepare_df(df, columns)
    if prepared.empty:
        return 0
    records = prepared.to_dict(orient="records")
    col_list = ", ".join(f"`{c}`" for c in columns)
    param_list = ", ".join(f":{c}" for c in columns)
    sql = text(f"INSERT INTO `{table_name}` ({col_list}) VALUES ({param_list})")
    conn.execute(sql, records)
    return len(records)


def run_load_mysql(
    ingest_result: IngestResult,
    enrich_result: EnrichCohortsResult,
    status_message: str = "COMPLETED",
    init_schema: bool = False,
) -> LoadMySQLResult:
    started_at = datetime.now()
    engine = get_mysql_engine(create_db_if_missing=True)

    if init_schema or not _tables_exist(engine, REQUIRED_TABLES):
        ensure_schema(engine)

    dim_date_cols = [
        "date_key",
        "full_date",
        "year_num",
        "quarter_num",
        "month_num",
        "month_name",
        "year_month",
        "week_of_year",
        "day_of_week",
        "day_name",
        "is_weekend",
    ]
    dim_channel_cols = [
        "channel_name",
        "acquisition_share",
        "avg_cac_per_customer",
        "monthly_base_spend",
    ]
    dim_customer_cols = [
        "customer_id",
        "country",
        "acquisition_channel",
        "cohort_month",
        "first_order_date",
        "first_order_date_key",
        "last_order_date",
        "total_orders",
        "lifetime_revenue",
        "lifetime_gross_profit",
    ]
    fcm_cols = [
        "cohort_month",
        "cohort_start_date",
        "cohort_start_date_key",
        "acquisition_channel",
        "months_since_acquisition",
        "activity_month",
        "cohort_size_customers",
        "active_customers",
        "retention_rate",
        "period_revenue",
        "period_gross_profit",
        "cumulative_revenue",
        "cumulative_gross_profit",
        "cumulative_arpu",
        "cumulative_ltv_per_customer",
    ]
    fcp_cols = [
        "cohort_month",
        "cohort_start_date",
        "cohort_start_date_key",
        "acquisition_channel",
        "acquired_customers",
        "total_marketing_spend",
        "blended_cac",
        "month_0_gross_profit",
        "cumulative_gross_profit_latest",
        "payback_period_months",
        "payback_status",
        "ltv_to_cac_ratio",
    ]
    flc_cols = [
        "cohort_month",
        "acquisition_channel",
        "horizon_month",
        "retained_customers",
        "retention_pct",
        "cumulative_revenue_per_cust",
        "cumulative_gross_profit_per_cust",
        "cumulative_ltv_cac_ratio",
    ]
    quarantine_cols = [
        "source_file",
        "source_row_num",
        "raw_invoice",
        "raw_stock_code",
        "raw_description",
        "raw_quantity",
        "raw_invoice_date",
        "raw_price",
        "raw_customer_id",
        "raw_country",
        "quarantine_stage",
        "quarantine_reason",
    ]

    fcp_df = enrich_result.fact_cac_payback_df
    cohorts_count = int(fcp_df["cohort_month"].nunique()) if not fcp_df.empty else 0

    with engine.begin() as conn:
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 0"))
        for tbl in [
            "fact_ltv_curves",
            "fact_cac_payback",
            "fact_cohort_metrics",
            "quarantine_rows",
            "dim_customer",
            "dim_channel",
            "dim_date",
        ]:
            conn.execute(text(f"TRUNCATE TABLE `{tbl}`"))
        conn.execute(text("SET FOREIGN_KEY_CHECKS = 1"))

        _insert_dataframe(conn, "dim_date", enrich_result.dim_date_df, dim_date_cols)
        _insert_dataframe(conn, "dim_channel", enrich_result.dim_channel_df, dim_channel_cols)
        _insert_dataframe(conn, "dim_customer", enrich_result.dim_customer_df, dim_customer_cols)
        _insert_dataframe(conn, "fact_cohort_metrics", enrich_result.fact_cohort_metrics_df, fcm_cols)
        _insert_dataframe(conn, "fact_cac_payback", enrich_result.fact_cac_payback_df, fcp_cols)
        _insert_dataframe(conn, "fact_ltv_curves", enrich_result.fact_ltv_curves_df, flc_cols)
        q_loaded = _insert_dataframe(conn, "quarantine_rows", ingest_result.quarantine_df, quarantine_cols)

        completed_at = datetime.now()
        conn.execute(
            text(
                """
                INSERT INTO pipeline_run_log (
                    run_started_at,
                    run_completed_at,
                    snapshot_date,
                    raw_rows_read,
                    clean_rows_used,
                    quarantined_rows_count,
                    cohorts_processed,
                    status_message
                ) VALUES (
                    :run_started_at,
                    :run_completed_at,
                    :snapshot_date,
                    :raw_rows_read,
                    :clean_rows_used,
                    :quarantined_rows_count,
                    :cohorts_processed,
                    :status_message
                )
                """
            ),
            {
                "run_started_at": started_at,
                "run_completed_at": completed_at,
                "snapshot_date": config.SNAPSHOT_DATE,
                "raw_rows_read": ingest_result.raw_rows_read,
                "clean_rows_used": ingest_result.clean_rows_count,
                "quarantined_rows_count": q_loaded,
                "cohorts_processed": cohorts_count,
                "status_message": status_message[:255],
            },
        )
        run_id_val = conn.execute(text("SELECT LAST_INSERT_ID()")).scalar()

    engine.dispose()

    return LoadMySQLResult(
        run_id=int(run_id_val) if run_id_val is not None else None,
        cohorts_processed=cohorts_count,
        quarantine_rows_loaded=q_loaded,
    )


if __name__ == "__main__":
    ing = run_ingest()
    enr = run_enrich_cohorts(ing)
    res = run_load_mysql(ing, enr, init_schema=True)
    print(
        f"Run #{res.run_id} loaded -> cohorts={res.cohorts_processed:,}, "
        f"quarantine={res.quarantine_rows_loaded:,}"
    )