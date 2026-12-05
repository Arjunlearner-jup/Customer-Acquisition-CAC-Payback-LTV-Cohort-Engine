from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import pandas as pd

import config
from src.ingest import IngestResult, run_ingest


@dataclass
class EnrichCohortsResult:
    dim_date_df: pd.DataFrame
    dim_channel_df: pd.DataFrame
    dim_customer_df: pd.DataFrame
    fact_cohort_metrics_df: pd.DataFrame
    fact_cac_payback_df: pd.DataFrame
    fact_ltv_curves_df: pd.DataFrame


def _build_dim_date(min_dt: date, max_dt: date) -> pd.DataFrame:
    start_d = min(min_dt, config.SNAPSHOT_DATE) - timedelta(days=7)
    end_d = max(max_dt, config.SNAPSHOT_DATE) + timedelta(days=30)
    dates = pd.date_range(start=start_d, end=end_d, freq="D")

    df = pd.DataFrame({"full_ts": dates})
    df["full_date"] = df["full_ts"].dt.date
    df["date_key"] = df["full_ts"].dt.strftime("%Y%m%d").astype(int)
    df["year_num"] = df["full_ts"].dt.year.astype(int)
    df["quarter_num"] = df["full_ts"].dt.quarter.astype(int)
    df["month_num"] = df["full_ts"].dt.month.astype(int)
    df["month_name"] = df["full_ts"].dt.strftime("%B")
    df["year_month"] = df["full_ts"].dt.strftime("%Y-%m")
    df["week_of_year"] = df["full_ts"].dt.isocalendar().week.astype(int)
    df["day_of_week"] = (df["full_ts"].dt.dayofweek + 1).astype(int)
    df["day_name"] = df["full_ts"].dt.strftime("%A")
    df["is_weekend"] = df["full_ts"].dt.dayofweek.isin([5, 6]).astype(int)

    return df[
        [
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
    ].reset_index(drop=True)


def _build_dim_channel() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "channel_name": ch_name,
                "acquisition_share": round(share, 4),
                "avg_cac_per_customer": round(cac, 2),
                "monthly_base_spend": round(spend, 2),
            }
            for ch_name, share, cac, spend in config.CHANNEL_PROFILES
        ]
    )


def _month_diff(activity_ym: str, cohort_ym: str) -> int:
    ay, am = map(int, activity_ym.split("-"))
    cy, cm = map(int, cohort_ym.split("-"))
    return (ay - cy) * 12 + (am - cm)


def run_enrich_cohorts(ingest_result: IngestResult) -> EnrichCohortsResult:
    lines = ingest_result.clean_lines_df.copy()
    dim_channel_df = _build_dim_channel()

    if lines.empty:
        empty_date = _build_dim_date(config.SNAPSHOT_DATE, config.SNAPSHOT_DATE)
        return EnrichCohortsResult(
            dim_date_df=empty_date,
            dim_channel_df=dim_channel_df,
            dim_customer_df=pd.DataFrame(),
            fact_cohort_metrics_df=pd.DataFrame(),
            fact_cac_payback_df=pd.DataFrame(),
            fact_ltv_curves_df=pd.DataFrame(),
        )

    # Order-level aggregation per customer & month
    cust_agg = (
        lines.groupby("customer_id", as_index=False)
        .agg(
            country=("country", "first"),
            first_order_date=("invoice_date", "min"),
            last_order_date=("invoice_date", "max"),
            total_orders=("invoice_id", "nunique"),
            lifetime_revenue=("line_revenue", "sum"),
            lifetime_gross_profit=("line_gross_profit", "sum"),
        )
        .sort_values("customer_id")
        .reset_index(drop=True)
    )
    cust_agg["cohort_month"] = pd.to_datetime(cust_agg["first_order_date"]).dt.strftime("%Y-%m")
    cust_agg["first_order_date_key"] = (
        pd.to_datetime(cust_agg["first_order_date"]).dt.strftime("%Y%m%d").astype(int)
    )
    cust_agg["lifetime_revenue"] = cust_agg["lifetime_revenue"].round(2)
    cust_agg["lifetime_gross_profit"] = cust_agg["lifetime_gross_profit"].round(2)

    # Deterministic acquisition channel assignment per customer
    rng = np.random.default_rng(config.RANDOM_SEED)
    channels = [c[0] for c in config.CHANNEL_PROFILES]
    shares = np.array([c[1] for c in config.CHANNEL_PROFILES], dtype=float)
    shares = shares / shares.sum()
    cust_agg["acquisition_channel"] = rng.choice(channels, size=len(cust_agg), p=shares)

    dim_customer_df = cust_agg[
        [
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
    ].copy()

    # Join cohort & channel onto clean transaction lines
    cust_lookup = dim_customer_df[["customer_id", "acquisition_channel", "cohort_month", "first_order_date"]]
    enriched_lines = lines.merge(cust_lookup, on="customer_id", how="inner")
    enriched_lines["months_since_acquisition"] = [
        _month_diff(act_m, coh_m)
        for act_m, coh_m in zip(enriched_lines["activity_month"], enriched_lines["cohort_month"])
    ]
    enriched_lines = enriched_lines[enriched_lines["months_since_acquisition"] >= 0].copy()

    # Cohort sizing by (cohort_month, acquisition_channel)
    cohort_sizes = (
        dim_customer_df.groupby(["cohort_month", "acquisition_channel"], as_index=False)
        .agg(
            cohort_size_customers=("customer_id", "nunique"),
            cohort_start_date=("first_order_date", "min"),
        )
    )
    cohort_sizes["cohort_start_date_key"] = (
        pd.to_datetime(cohort_sizes["cohort_start_date"]).dt.strftime("%Y%m%d").astype(int)
    )

    # Active customers & revenue/GP by (cohort_month, acquisition_channel, months_since_acquisition, activity_month)
    monthly_act = (
        enriched_lines.groupby(
            ["cohort_month", "acquisition_channel", "months_since_acquisition", "activity_month"],
            as_index=False,
        )
        .agg(
            active_customers=("customer_id", "nunique"),
            period_revenue=("line_revenue", "sum"),
            period_gross_profit=("line_gross_profit", "sum"),
        )
        .merge(cohort_sizes, on=["cohort_month", "acquisition_channel"], how="inner")
    )

    monthly_act = monthly_act.sort_values(
        ["cohort_month", "acquisition_channel", "months_since_acquisition", "activity_month"]
    ).reset_index(drop=True)

    grp_cols = ["cohort_month", "acquisition_channel"]
    monthly_act["cumulative_revenue"] = (
        monthly_act.groupby(grp_cols)["period_revenue"].cumsum().round(2)
    )
    monthly_act["cumulative_gross_profit"] = (
        monthly_act.groupby(grp_cols)["period_gross_profit"].cumsum().round(2)
    )
    monthly_act["period_revenue"] = monthly_act["period_revenue"].round(2)
    monthly_act["period_gross_profit"] = monthly_act["period_gross_profit"].round(2)
    monthly_act["retention_rate"] = (
        monthly_act["active_customers"] / monthly_act["cohort_size_customers"].replace(0, np.nan)
    ).fillna(0.0).round(4)
    monthly_act["cumulative_arpu"] = (
        monthly_act["cumulative_revenue"] / monthly_act["cohort_size_customers"].replace(0, np.nan)
    ).fillna(0.0).round(2)
    monthly_act["cumulative_ltv_per_customer"] = (
        monthly_act["cumulative_gross_profit"] / monthly_act["cohort_size_customers"].replace(0, np.nan)
    ).fillna(0.0).round(2)

    fact_cohort_metrics_df = monthly_act[
        [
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
    ].copy()

    # CAC & Payback table per (cohort_month, acquisition_channel)
    cac_map = {c[0]: c[2] for c in config.CHANNEL_PROFILES}
    spend_map = {c[0]: c[3] for c in config.CHANNEL_PROFILES}

    payback_rows: list[dict] = []
    for _, c_row in cohort_sizes.iterrows():
        c_month = c_row["cohort_month"]
        ch_name = c_row["acquisition_channel"]
        acq_custs = int(c_row["cohort_size_customers"])

        sub = fact_cohort_metrics_df[
            (fact_cohort_metrics_df["cohort_month"] == c_month)
            & (fact_cohort_metrics_df["acquisition_channel"] == ch_name)
        ].sort_values("months_since_acquisition")

        m0_gp = float(sub[sub["months_since_acquisition"] == 0]["cumulative_gross_profit"].max()) if not sub.empty else 0.0
        if np.isnan(m0_gp):
            m0_gp = 0.0

        latest_gp = float(sub["cumulative_gross_profit"].max()) if not sub.empty else 0.0
        if np.isnan(latest_gp):
            latest_gp = 0.0

        unit_cac = cac_map.get(ch_name, 25.0)
        base_spend = spend_map.get(ch_name, 1000.0)
        total_spend = round(max(base_spend * 0.4, acq_custs * unit_cac), 2)
        blended_cac = round(total_spend / acq_custs, 2) if acq_custs > 0 else 0.0

        # Estimate payback month from cumulative gross profit trajectory
        payback_month: float | None = None
        if total_spend <= 0 or m0_gp >= total_spend:
            payback_month = 0.0
        else:
            prev_m = 0
            prev_gp = 0.0
            for _, m_row in sub.iterrows():
                curr_m = int(m_row["months_since_acquisition"])
                curr_gp = float(m_row["cumulative_gross_profit"])
                if curr_gp >= total_spend:
                    if curr_gp > prev_gp and curr_m > prev_m:
                        frac = (total_spend - prev_gp) / (curr_gp - prev_gp)
                        payback_month = round(prev_m + max(0.0, min(1.0, frac)) * (curr_m - prev_m), 2)
                    else:
                        payback_month = float(curr_m)
                    break
                prev_m = curr_m
                prev_gp = curr_gp

        ltv_cac = round(latest_gp / total_spend, 2) if total_spend > 0 else 0.0
        if payback_month is not None and payback_month <= config.TARGET_PAYBACK_MONTHS:
            status = "RECOVERED"
        elif ltv_cac >= 1.0:
            status = "IN_PROGRESS"
        else:
            status = "AT_RISK"

        payback_rows.append(
            {
                "cohort_month": c_month,
                "cohort_start_date": c_row["cohort_start_date"],
                "cohort_start_date_key": int(c_row["cohort_start_date_key"]),
                "acquisition_channel": ch_name,
                "acquired_customers": acq_custs,
                "total_marketing_spend": total_spend,
                "blended_cac": blended_cac,
                "month_0_gross_profit": round(m0_gp, 2),
                "cumulative_gross_profit_latest": round(latest_gp, 2),
                "payback_period_months": payback_month,
                "payback_status": status,
                "ltv_to_cac_ratio": ltv_cac,
            }
        )

    fact_cac_payback_df = pd.DataFrame(payback_rows)

    
    # LTV horizon curves at configured month milestones.
    # Retention is measured at the EXACT horizon month.
    # Cumulative revenue and gross profit are carried forward
    # from the last observed month at or before the horizon.
    #
    # Only include fully completed calendar-month horizons.
    # The snapshot month is incomplete and is excluded.

    ltv_rows: list[dict] = []

    spend_lookup = {
        (r["cohort_month"], r["acquisition_channel"]):
            float(r["total_marketing_spend"])
        for _, r in fact_cac_payback_df.iterrows()
    }

    snapshot_month = pd.Period(config.SNAPSHOT_DATE, freq="M")

    for _, c_row in cohort_sizes.iterrows():
        c_month = c_row["cohort_month"]
        ch_name = c_row["acquisition_channel"]
        c_size = int(c_row["cohort_size_customers"])

        total_spend = spend_lookup.get((c_month, ch_name), 1.0)

        sub = fact_cohort_metrics_df[
            (fact_cohort_metrics_df["cohort_month"] == c_month)
            & (fact_cohort_metrics_df["acquisition_channel"] == ch_name)
        ].sort_values("months_since_acquisition")

        if sub.empty:
            continue

        cohort_period = pd.Period(c_month, freq="M")

        for h in config.COHORT_HORIZON_MONTHS:
            target_period = cohort_period + int(h)

            # Exclude incomplete/current reporting month.
            if target_period >= snapshot_month:
                continue

            # Exact-month activity determines retention.
            exact_month = sub[
                sub["months_since_acquisition"] == int(h)
            ]

            if exact_month.empty:
                retained = 0
            else:
                retained = int(exact_month.iloc[0]["active_customers"])

            ret_pct = (
                round((retained / c_size) * 100.0, 2)
                if c_size > 0 else 0.0
            )

            # Cumulative financial metrics are carried forward
            # because cumulative values remain valid between purchases.
            eligible = sub[
                sub["months_since_acquisition"] <= int(h)
            ]

            if eligible.empty:
                cum_rev_cust = 0.0
                cum_gp_cust = 0.0
                cum_gp_total = 0.0
            else:
                last_pt = eligible.iloc[-1]

                cum_rev_cust = float(last_pt["cumulative_arpu"])
                cum_gp_cust = float(
                    last_pt["cumulative_ltv_per_customer"]
                )
                cum_gp_total = float(
                    last_pt["cumulative_gross_profit"]
                )

            ltv_cac_h = (
                round(cum_gp_total / total_spend, 2)
                if total_spend > 0 else 0.0
            )

            ltv_rows.append(
                {
                    "cohort_month": c_month,
                    "acquisition_channel": ch_name,
                    "horizon_month": int(h),
                    "retained_customers": retained,
                    "retention_pct": ret_pct,
                    "cumulative_revenue_per_cust": round(
                        cum_rev_cust, 2
                    ),
                    "cumulative_gross_profit_per_cust": round(
                        cum_gp_cust, 2
                    ),
                    "cumulative_ltv_cac_ratio": ltv_cac_h,
                }
            )

    fact_ltv_curves_df = pd.DataFrame(ltv_rows)

    min_d = min(lines["invoice_date"])
    max_d = max(lines["invoice_date"])
    dim_date_df = _build_dim_date(min_d, max_d)

    return EnrichCohortsResult(
        dim_date_df=dim_date_df,
        dim_channel_df=dim_channel_df,
        dim_customer_df=dim_customer_df,
        fact_cohort_metrics_df=fact_cohort_metrics_df,
        fact_cac_payback_df=fact_cac_payback_df,
        fact_ltv_curves_df=fact_ltv_curves_df,
    )


if __name__ == "__main__":
    ing = run_ingest()
    enr = run_enrich_cohorts(ing)
    print(f"dim_customer: {len(enr.dim_customer_df):,} rows")
    print(f"dim_date: {len(enr.dim_date_df):,} rows")
    print(f"fact_cohort_metrics: {len(enr.fact_cohort_metrics_df):,} rows")
    print(f"fact_cac_payback: {len(enr.fact_cac_payback_df):,} rows")
    print(f"fact_ltv_curves: {len(enr.fact_ltv_curves_df):,} rows")