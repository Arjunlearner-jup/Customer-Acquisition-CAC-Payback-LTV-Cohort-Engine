from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fpdf import FPDF
from fpdf.enums import XPos, YPos
import pandas as pd
from sqlalchemy import text

import config
from src.enrich_cohorts import EnrichCohortsResult, run_enrich_cohorts
from src.ingest import IngestResult, run_ingest
from src.load_mysql import get_mysql_engine


@dataclass
class ReportResult:
    pdf_path: Path
    total_customers: int
    total_marketing_spend: float
    blended_cac: float
    avg_ltv_cac_ratio: float
    quarantined_rows_count: int


def _safe_text(val: Any) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    text_val = str(val)
    replacements = {
        "\u2014": "-",
        "\u2013": "-",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u20ac": "EUR ",
        "\u00a3": "GBP ",
    }
    for src_ch, dst_ch in replacements.items():
        text_val = text_val.replace(src_ch, dst_ch)
    return text_val.encode("latin-1", errors="replace").decode("latin-1")


def _load_metrics_from_mysql() -> dict[str, Any] | None:
    try:
        engine = get_mysql_engine(create_db_if_missing=False)
        with engine.connect() as conn:
            ch_df = pd.read_sql(
                text(
                    """
                    SELECT
                        acquisition_channel,
                        total_acquired_customers,
                        total_spend,
                        weighted_cac,
                        avg_payback_months,
                        avg_ltv_cac_ratio
                    FROM vw_cac_payback_summary
                    ORDER BY total_spend DESC
                    """
                ),
                conn,
            )

            ltv_df = pd.read_sql(
                text(
                    """
                    SELECT
                        acquisition_channel,
                        horizon_month,
                        ROUND(AVG(retention_pct), 1) AS avg_retention_pct,
                        ROUND(AVG(cumulative_revenue_per_cust), 2) AS avg_cum_rev,
                        ROUND(AVG(cumulative_gross_profit_per_cust), 2) AS avg_cum_gp,
                        ROUND(AVG(cumulative_ltv_cac_ratio), 2) AS avg_ltv_cac
                    FROM fact_ltv_curves
                    GROUP BY acquisition_channel, horizon_month
                    ORDER BY acquisition_channel, horizon_month
                    """
                ),
                conn,
            )

            q_cnt = conn.execute(text("SELECT COUNT(*) FROM quarantine_rows")).scalar() or 0
            cust_cnt = conn.execute(text("SELECT COUNT(*) FROM dim_customer")).scalar() or 0

        engine.dispose()
        return {
            "ch_df": ch_df,
            "ltv_df": ltv_df,
            "quarantined_rows_count": int(q_cnt),
            "total_customers": int(cust_cnt),
        }
    except Exception:
        return None


def _build_metrics_from_frames(
    ingest_result: IngestResult,
    enrich_result: EnrichCohortsResult,
) -> dict[str, Any]:
    fcp = enrich_result.fact_cac_payback_df.copy()
    flc = enrich_result.fact_ltv_curves_df.copy()

    if not fcp.empty:
        ch_df = (
            fcp.groupby("acquisition_channel", as_index=False)
            .agg(
                total_acquired_customers=("acquired_customers", "sum"),
                total_spend=("total_marketing_spend", "sum"),
                avg_payback_months=("payback_period_months", "mean"),
                avg_ltv_cac_ratio=("ltv_to_cac_ratio", "mean"),
            )
            .sort_values("total_spend", ascending=False)
        )
        ch_df["weighted_cac"] = (
            ch_df["total_spend"] / ch_df["total_acquired_customers"].replace(0, pd.NA)
        ).fillna(0.0).round(2)
        ch_df["total_spend"] = ch_df["total_spend"].round(2)
        ch_df["avg_payback_months"] = ch_df["avg_payback_months"].fillna(0.0).round(2)
        ch_df["avg_ltv_cac_ratio"] = ch_df["avg_ltv_cac_ratio"].fillna(0.0).round(2)
    else:
        ch_df = pd.DataFrame(
            columns=[
                "acquisition_channel",
                "total_acquired_customers",
                "total_spend",
                "weighted_cac",
                "avg_payback_months",
                "avg_ltv_cac_ratio",
            ]
        )

    if not flc.empty:
        ltv_df = (
            flc.groupby(["acquisition_channel", "horizon_month"], as_index=False)
            .agg(
                avg_retention_pct=("retention_pct", "mean"),
                avg_cum_rev=("cumulative_revenue_per_cust", "mean"),
                avg_cum_gp=("cumulative_gross_profit_per_cust", "mean"),
                avg_ltv_cac=("cumulative_ltv_cac_ratio", "mean"),
            )
            .sort_values(["acquisition_channel", "horizon_month"])
        )
        for col in ["avg_retention_pct", "avg_cum_rev", "avg_cum_gp", "avg_ltv_cac"]:
            ltv_df[col] = ltv_df[col].round(2)
    else:
        ltv_df = pd.DataFrame(
            columns=[
                "acquisition_channel",
                "horizon_month",
                "avg_retention_pct",
                "avg_cum_rev",
                "avg_cum_gp",
                "avg_ltv_cac",
            ]
        )

    return {
        "ch_df": ch_df,
        "ltv_df": ltv_df,
        "quarantined_rows_count": int(len(ingest_result.quarantine_df)),
        "total_customers": int(len(enrich_result.dim_customer_df)),
    }


class CohortPDF(FPDF):
    def header(self) -> None:
        self.set_font("Helvetica", "B", 13)
        self.cell(
            0,
            8,
            _safe_text("Customer Acquisition, CAC Payback & LTV Cohort Pack"),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        self.set_font("Helvetica", "", 9)
        self.set_text_color(90, 90, 90)
        self.cell(
            0,
            5,
            _safe_text(
                f"Snapshot: {config.SNAPSHOT_DATE} | Gross Margin: {config.GROSS_MARGIN_RATE * 100:.0f}% | "
                f"DB: {config.MYSQL_DATABASE}"
            ),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        self.set_text_color(0, 0, 0)
        self.ln(2)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(110, 110, 110)
        self.cell(0, 6, _safe_text(f"Page {self.page_no()}"), align="C")
        self.set_text_color(0, 0, 0)

    def section_title(self, title: str) -> None:
        self.set_font("Helvetica", "B", 11)
        self.set_fill_color(235, 240, 248)
        self.cell(
            0,
            7,
            _safe_text(f"  {title}"),
            fill=True,
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        self.ln(2)


def run_report(
    ingest_result: IngestResult | None = None,
    enrich_result: EnrichCohortsResult | None = None,
    prefer_mysql: bool = True,
) -> ReportResult:
    config.ensure_directories()

    metrics = _load_metrics_from_mysql() if prefer_mysql else None
    if metrics is None:
        if ingest_result is None or enrich_result is None:
            ingest_result = run_ingest()
            enrich_result = run_enrich_cohorts(ingest_result)
        metrics = _build_metrics_from_frames(ingest_result, enrich_result)

    ch_df: pd.DataFrame = metrics["ch_df"]
    ltv_df: pd.DataFrame = metrics["ltv_df"]
    total_custs = int(metrics["total_customers"])
    q_count = int(metrics["quarantined_rows_count"])

    total_spend = float(ch_df["total_spend"].sum()) if not ch_df.empty else 0.0
    blended_cac = round(total_spend / total_custs, 2) if total_custs > 0 else 0.0
    avg_ltv_cac = round(float(ch_df["avg_ltv_cac_ratio"].mean()), 2) if not ch_df.empty else 0.0

    pdf = CohortPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_page()

    # 1. Executive KPIs
    pdf.section_title("1. Executive Acquisition, CAC Payback & LTV Summary")
    pdf.set_font("Helvetica", "", 10)
    kpi_lines = [
        f"Acquired Customers: {total_custs:,}   |   Total Marketing Spend: {total_spend:,.2f}   |   Blended CAC: {blended_cac:,.2f}",
        f"Avg LTV:CAC Ratio: {avg_ltv_cac:.2f}x   |   Target Payback: <= {config.TARGET_PAYBACK_MONTHS} Months   |   Quarantined Rows: {q_count:,}",
    ]
    for line in kpi_lines:
        pdf.cell(0, 6, _safe_text(line), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(3)

    # 2. Channel CAC & Payback Table
    pdf.section_title("2. Channel CAC, Payback Period & LTV:CAC")
    pdf.set_font("Helvetica", "B", 8.5)
    col_w_ch = [52, 24, 30, 24, 30, 30]
    headers_ch = ["Channel", "Customers", "Spend", "CAC", "Payback (Mo)", "LTV:CAC"]
    for w, h in zip(col_w_ch, headers_ch):
        pdf.cell(w, 6, _safe_text(h), border=1)
    pdf.ln()

    pdf.set_font("Helvetica", "", 8.5)
    if ch_df.empty:
        pdf.cell(sum(col_w_ch), 6, _safe_text("No channel metrics available."), border=1, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    else:
        for _, r in ch_df.iterrows():
            pb_val = r["avg_payback_months"]
            pb_str = "N/A" if pd.isna(pb_val) else f"{float(pb_val):.2f}"
            vals = [
                str(r["acquisition_channel"]),
                f"{int(r['total_acquired_customers']):,}",
                f"{float(r['total_spend']):,.2f}",
                f"{float(r['weighted_cac']):,.2f}",
                pb_str,
                f"{float(r['avg_ltv_cac_ratio']):.2f}x",
            ]
            for w, v in zip(col_w_ch, vals):
                pdf.cell(w, 6, _safe_text(v), border=1)
            pdf.ln()
    pdf.ln(3)

    # 3. LTV Horizon Milestones
    pdf.section_title("3. LTV Curve Milestones by Channel & Month Horizon")
    pdf.set_font("Helvetica", "B", 8.5)
    col_w_ltv = [52, 24, 28, 28, 28, 30]
    headers_ltv = ["Channel", "Month", "Retain %", "Cum Rev/Cust", "Cum GP/Cust", "LTV:CAC"]
    for w, h in zip(col_w_ltv, headers_ltv):
        pdf.cell(w, 6, _safe_text(h), border=1)
    pdf.ln()

    pdf.set_font("Helvetica", "", 8.5)
    if ltv_df.empty:
        pdf.cell(sum(col_w_ltv), 6, _safe_text("No LTV horizon rows available."), border=1, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    else:
        for _, r in ltv_df.head(25).iterrows():
            vals = [
                str(r["acquisition_channel"]),
                f"M{int(r['horizon_month'])}",
                f"{float(r['avg_retention_pct']):.1f}%",
                f"{float(r['avg_cum_rev']):,.2f}",
                f"{float(r['avg_cum_gp']):,.2f}",
                f"{float(r['avg_ltv_cac']):.2f}x",
            ]
            for w, v in zip(col_w_ltv, vals):
                pdf.cell(w, 6, _safe_text(v), border=1)
            pdf.ln()

    out_path = config.PDF_REPORT_PATH
    out_path.parent.mkdir(parents=True, exist_ok=True)
    pdf.output(str(out_path))

    return ReportResult(
        pdf_path=out_path,
        total_customers=total_custs,
        total_marketing_spend=round(total_spend, 2),
        blended_cac=blended_cac,
        avg_ltv_cac_ratio=avg_ltv_cac,
        quarantined_rows_count=q_count,
    )


if __name__ == "__main__":
    res = run_report()
    print(f"PDF generated: {res.pdf_path}")
    print(
        f"Customers={res.total_customers:,} | Spend={res.total_marketing_spend:,.2f} | "
        f"Blended CAC={res.blended_cac:,.2f} | Avg LTV:CAC={res.avg_ltv_cac_ratio:.2f}x | "
        f"Quarantined={res.quarantined_rows_count:,}"
    )