CREATE DATABASE IF NOT EXISTS cohort_cac_ltv_engine
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE cohort_cac_ltv_engine;

DROP VIEW IF EXISTS vw_channel_unit_economics;
DROP VIEW IF EXISTS vw_cohort_retention_ltv;
DROP VIEW IF EXISTS vw_cac_payback_summary;

DROP TABLE IF EXISTS fact_ltv_curves;
DROP TABLE IF EXISTS fact_cac_payback;
DROP TABLE IF EXISTS fact_cohort_metrics;
DROP TABLE IF EXISTS quarantine_rows;
DROP TABLE IF EXISTS pipeline_run_log;
DROP TABLE IF EXISTS dim_channel;
DROP TABLE IF EXISTS dim_customer;
DROP TABLE IF EXISTS dim_date;

-- ============================================================================
-- 1. Dimensions
-- ============================================================================

CREATE TABLE dim_date (
    date_key INT PRIMARY KEY,                 -- YYYYMMDD
    full_date DATE NOT NULL UNIQUE,
    year_num INT NOT NULL,
    quarter_num INT NOT NULL,
    month_num INT NOT NULL,
    month_name VARCHAR(15) NOT NULL,
    `year_month` CHAR(7) NOT NULL,            -- YYYY-MM
    week_of_year INT NOT NULL,
    day_of_week INT NOT NULL,
    day_name VARCHAR(15) NOT NULL,
    is_weekend TINYINT(1) NOT NULL DEFAULT 0,
    INDEX idx_dim_date_ym (`year_month`)
) ENGINE=InnoDB;

CREATE TABLE dim_channel (
    channel_id INT AUTO_INCREMENT PRIMARY KEY,
    channel_name VARCHAR(60) NOT NULL UNIQUE,
    acquisition_share DECIMAL(6, 4) NOT NULL,
    avg_cac_per_customer DECIMAL(12, 2) NOT NULL,
    monthly_base_spend DECIMAL(14, 2) NOT NULL
) ENGINE=InnoDB;

CREATE TABLE dim_customer (
    customer_id VARCHAR(32) PRIMARY KEY,
    country VARCHAR(100) NOT NULL,
    acquisition_channel VARCHAR(60) NOT NULL,
    cohort_month CHAR(7) NOT NULL,            -- YYYY-MM of first positive order
    first_order_date DATE NOT NULL,
    first_order_date_key INT NOT NULL,
    last_order_date DATE NOT NULL,
    total_orders INT NOT NULL DEFAULT 0,
    lifetime_revenue DECIMAL(14, 2) NOT NULL DEFAULT 0.00,
    lifetime_gross_profit DECIMAL(14, 2) NOT NULL DEFAULT 0.00,
    INDEX idx_dim_cust_cohort (cohort_month),
    INDEX idx_dim_cust_channel (acquisition_channel),
    CONSTRAINT fk_cust_first_date FOREIGN KEY (first_order_date_key) REFERENCES dim_date (date_key)
) ENGINE=InnoDB;

-- ============================================================================
-- 2. Fact Tables
-- ============================================================================

CREATE TABLE fact_cohort_metrics (
    cohort_metric_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    cohort_month CHAR(7) NOT NULL,            -- YYYY-MM
    cohort_start_date DATE NOT NULL,
    cohort_start_date_key INT NOT NULL,
    acquisition_channel VARCHAR(60) NOT NULL,
    months_since_acquisition INT NOT NULL,    -- 0, 1, 2, ...
    activity_month CHAR(7) NOT NULL,          -- YYYY-MM
    cohort_size_customers INT NOT NULL,
    active_customers INT NOT NULL,
    retention_rate DECIMAL(8, 4) NOT NULL,
    period_revenue DECIMAL(14, 2) NOT NULL DEFAULT 0.00,
    period_gross_profit DECIMAL(14, 2) NOT NULL DEFAULT 0.00,
    cumulative_revenue DECIMAL(14, 2) NOT NULL DEFAULT 0.00,
    cumulative_gross_profit DECIMAL(14, 2) NOT NULL DEFAULT 0.00,
    cumulative_arpu DECIMAL(14, 2) NOT NULL DEFAULT 0.00,
    cumulative_ltv_per_customer DECIMAL(14, 2) NOT NULL DEFAULT 0.00,
    INDEX idx_fcm_cohort (cohort_month, acquisition_channel, months_since_acquisition),
    CONSTRAINT fk_fcm_cohort_date FOREIGN KEY (cohort_start_date_key) REFERENCES dim_date (date_key)
) ENGINE=InnoDB;

CREATE TABLE fact_cac_payback (
    cac_payback_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    cohort_month CHAR(7) NOT NULL,
    cohort_start_date DATE NOT NULL,
    cohort_start_date_key INT NOT NULL,
    acquisition_channel VARCHAR(60) NOT NULL,
    acquired_customers INT NOT NULL,
    total_marketing_spend DECIMAL(14, 2) NOT NULL,
    blended_cac DECIMAL(12, 2) NOT NULL,
    month_0_gross_profit DECIMAL(14, 2) NOT NULL DEFAULT 0.00,
    cumulative_gross_profit_latest DECIMAL(14, 2) NOT NULL DEFAULT 0.00,
    payback_period_months DECIMAL(6, 2) NULL,
    payback_status VARCHAR(24) NOT NULL,      -- RECOVERED, IN_PROGRESS, AT_RISK
    ltv_to_cac_ratio DECIMAL(8, 2) NOT NULL DEFAULT 0.00,
    INDEX idx_fcp_cohort_channel (cohort_month, acquisition_channel),
    CONSTRAINT fk_fcp_cohort_date FOREIGN KEY (cohort_start_date_key) REFERENCES dim_date (date_key)
) ENGINE=InnoDB;

CREATE TABLE fact_ltv_curves (
    ltv_curve_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    cohort_month CHAR(7) NOT NULL,
    acquisition_channel VARCHAR(60) NOT NULL,
    horizon_month INT NOT NULL,               -- 0, 1, 3, 6, 12
    retained_customers INT NOT NULL,
    retention_pct DECIMAL(8, 2) NOT NULL,
    cumulative_revenue_per_cust DECIMAL(12, 2) NOT NULL,
    cumulative_gross_profit_per_cust DECIMAL(12, 2) NOT NULL,
    cumulative_ltv_cac_ratio DECIMAL(8, 2) NOT NULL,
    INDEX idx_flc_lookup (acquisition_channel, horizon_month, cohort_month)
) ENGINE=InnoDB;

-- ============================================================================
-- 3. Quarantine & Run Audit Tables
-- ============================================================================

CREATE TABLE quarantine_rows (
    quarantine_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    source_file VARCHAR(255) NOT NULL,
    source_row_num INT NULL,
    raw_invoice VARCHAR(64) NULL,
    raw_stock_code VARCHAR(64) NULL,
    raw_description VARCHAR(255) NULL,
    raw_quantity VARCHAR(64) NULL,
    raw_invoice_date VARCHAR(64) NULL,
    raw_price VARCHAR(64) NULL,
    raw_customer_id VARCHAR(64) NULL,
    raw_country VARCHAR(100) NULL,
    quarantine_stage VARCHAR(40) NOT NULL,
    quarantine_reason VARCHAR(255) NOT NULL,
    quarantined_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB;

CREATE TABLE pipeline_run_log (
    run_id BIGINT AUTO_INCREMENT PRIMARY KEY,
    run_started_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    run_completed_at TIMESTAMP NULL,
    snapshot_date DATE NOT NULL,
    raw_rows_read INT NOT NULL DEFAULT 0,
    clean_rows_used INT NOT NULL DEFAULT 0,
    quarantined_rows_count INT NOT NULL DEFAULT 0,
    cohorts_processed INT NOT NULL DEFAULT 0,
    status_message VARCHAR(255) NULL
) ENGINE=InnoDB;

-- ============================================================================
-- 4. Analytical Views (for PDF Report & Power BI PBIP)
-- ============================================================================

CREATE VIEW vw_cac_payback_summary AS
SELECT
    acquisition_channel,
    COUNT(DISTINCT cohort_month) AS cohort_count,
    SUM(acquired_customers) AS total_acquired_customers,
    ROUND(SUM(total_marketing_spend), 2) AS total_spend,
    ROUND(SUM(total_marketing_spend) / NULLIF(SUM(acquired_customers), 0), 2) AS weighted_cac,
    ROUND(AVG(payback_period_months), 2) AS avg_payback_months,
    ROUND(AVG(ltv_to_cac_ratio), 2) AS avg_ltv_cac_ratio
FROM fact_cac_payback
GROUP BY acquisition_channel;

CREATE VIEW vw_cohort_retention_ltv AS
SELECT
    cohort_month,
    acquisition_channel,
    months_since_acquisition,
    MAX(cohort_size_customers) AS cohort_size,
    SUM(active_customers) AS active_customers,
    ROUND(AVG(retention_rate) * 100, 2) AS retention_pct,
    ROUND(SUM(cumulative_revenue), 2) AS cumulative_revenue,
    ROUND(SUM(cumulative_gross_profit), 2) AS cumulative_gross_profit,
    ROUND(AVG(cumulative_ltv_per_customer), 2) AS avg_ltv_per_customer
FROM fact_cohort_metrics
GROUP BY cohort_month, acquisition_channel, months_since_acquisition;

CREATE VIEW vw_channel_unit_economics AS
SELECT
    p.acquisition_channel,
    p.cohort_month,
    p.acquired_customers,
    p.total_marketing_spend,
    p.blended_cac,
    p.cumulative_gross_profit_latest,
    p.payback_period_months,
    p.payback_status,
    p.ltv_to_cac_ratio
FROM fact_cac_payback p;