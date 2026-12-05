"""
Complete Power BI PBIP generator for the Customer Acquisition, CAC Payback
& LTV Cohort Engine.

Run from the project root:
    python src/scaffold_pbip.py

Preview without writing:
    python src/scaffold_pbip.py --dry-run

Replace an existing generated PBIP project (a timestamped backup is made):
    python src/scaffold_pbip.py --force

The generator reads the project's config.py and builds a semantic model from
the known schema.sql structure. It does not execute schema.sql or modify MySQL.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ScaffoldResult:
    pbip_file: Path
    semantic_model_dir: Path
    report_dir: Path
    tables_created: int
    measures_created: int
    visuals_created: int


# ---------------------------------------------------------------------------
# Project configuration
# ---------------------------------------------------------------------------

def load_config():
    """Load the project's root config.py regardless of the current directory."""
    project_root = Path(__file__).resolve().parents[1]
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    try:
        import config  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            f"Could not import config.py from project root: {project_root}"
        ) from exc

    required = ("PBIP_DIR", "PBIP_PROJECT_NAME", "MYSQL_HOST",
                "MYSQL_PORT", "MYSQL_DATABASE")
    missing = [name for name in required if not hasattr(config, name)]
    if missing:
        raise RuntimeError(
            "config.py is missing required settings: " + ", ".join(missing)
        )
    return project_root, config


def write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.lstrip("\ufeff"), encoding="utf-8", newline="\n")


def write_json(path: Path, payload: dict[str, Any]) -> None:
    write_text(path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")


def new_lineage() -> str:
    return str(uuid.uuid4())


def safe_identifier(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", value)


# ---------------------------------------------------------------------------
# Semantic model schema
# ---------------------------------------------------------------------------

# Column metadata follows schema.sql. All source tables and views are imported
# from MySQL; the pipeline and schema.sql remain the source of truth.
TABLES: dict[str, list[tuple[str, str, str]]] = {
    "dim_date": [
        ("date_key", "int64", "none"), ("full_date", "dateTime", "none"),
        ("year_num", "int64", "sum"), ("quarter_num", "int64", "sum"),
        ("month_num", "int64", "sum"), ("month_name", "string", "none"),
        ("year_month", "string", "none"), ("week_of_year", "int64", "sum"),
        ("day_of_week", "int64", "sum"), ("day_name", "string", "none"),
        ("is_weekend", "boolean", "none"),
    ],
    "dim_channel": [
        ("channel_id", "int64", "none"), ("channel_name", "string", "none"),
        ("acquisition_share", "double", "average"),
        ("avg_cac_per_customer", "double", "average"),
        ("monthly_base_spend", "double", "sum"),
    ],
    "dim_customer": [
        ("customer_id", "string", "none"), ("country", "string", "none"),
        ("acquisition_channel", "string", "none"),
        ("cohort_month", "string", "none"),
        ("first_order_date", "dateTime", "none"),
        ("first_order_date_key", "int64", "none"),
        ("last_order_date", "dateTime", "none"),
        ("total_orders", "int64", "sum"),
        ("lifetime_revenue", "double", "sum"),
        ("lifetime_gross_profit", "double", "sum"),
    ],
    "fact_cohort_metrics": [
        ("cohort_metric_id", "int64", "none"), ("cohort_month", "string", "none"),
        ("cohort_start_date", "dateTime", "none"),
        ("cohort_start_date_key", "int64", "none"),
        ("acquisition_channel", "string", "none"),
        ("months_since_acquisition", "int64", "sum"),
        ("activity_month", "string", "none"),
        ("cohort_size_customers", "int64", "sum"),
        ("active_customers", "int64", "sum"),
        ("retention_rate", "double", "average"),
        ("period_revenue", "double", "sum"),
        ("period_gross_profit", "double", "sum"),
        ("cumulative_revenue", "double", "sum"),
        ("cumulative_gross_profit", "double", "sum"),
        ("cumulative_arpu", "double", "average"),
        ("cumulative_ltv_per_customer", "double", "average"),
    ],
    "fact_cac_payback": [
        ("cac_payback_id", "int64", "none"), ("cohort_month", "string", "none"),
        ("cohort_start_date", "dateTime", "none"),
        ("cohort_start_date_key", "int64", "none"),
        ("acquisition_channel", "string", "none"),
        ("acquired_customers", "int64", "sum"),
        ("total_marketing_spend", "double", "sum"),
        ("blended_cac", "double", "average"),
        ("month_0_gross_profit", "double", "sum"),
        ("cumulative_gross_profit_latest", "double", "sum"),
        ("payback_period_months", "double", "average"),
        ("payback_status", "string", "none"),
        ("ltv_to_cac_ratio", "double", "average"),
    ],
    "fact_ltv_curves": [
        ("ltv_curve_id", "int64", "none"), ("cohort_month", "string", "none"),
        ("acquisition_channel", "string", "none"),
        ("horizon_month", "int64", "sum"),
        ("retained_customers", "int64", "sum"),
        ("retention_pct", "double", "average"),
        ("cumulative_revenue_per_cust", "double", "average"),
        ("cumulative_gross_profit_per_cust", "double", "average"),
        ("cumulative_ltv_cac_ratio", "double", "average"),
    ],
    "vw_cac_payback_summary": [
        ("acquisition_channel", "string", "none"), ("cohort_count", "int64", "sum"),
        ("total_acquired_customers", "int64", "sum"), ("total_spend", "double", "sum"),
        ("weighted_cac", "double", "average"), ("avg_payback_months", "double", "average"),
        ("avg_ltv_cac_ratio", "double", "average"),
    ],
    "vw_cohort_retention_ltv": [
        ("cohort_month", "string", "none"), ("acquisition_channel", "string", "none"),
        ("months_since_acquisition", "int64", "sum"), ("cohort_size", "int64", "sum"),
        ("active_customers", "int64", "sum"), ("retention_pct", "double", "average"),
        ("cumulative_revenue", "double", "sum"),
        ("cumulative_gross_profit", "double", "sum"),
        ("avg_ltv_per_customer", "double", "average"),
    ],
    "vw_channel_unit_economics": [
        ("acquisition_channel", "string", "none"), ("cohort_month", "string", "none"),
        ("acquired_customers", "int64", "sum"), ("total_marketing_spend", "double", "sum"),
        ("blended_cac", "double", "average"),
        ("cumulative_gross_profit_latest", "double", "sum"),
        ("payback_period_months", "double", "average"),
        ("payback_status", "string", "none"), ("ltv_to_cac_ratio", "double", "average"),
    ],
}

MEASURES: list[tuple[str, str, str]] = [
    ("Total Acquired Customers",
     "SUM(fact_cac_payback[acquired_customers])", "#,0"),
    ("Total Marketing Spend",
     "SUM(fact_cac_payback[total_marketing_spend])", "€#,0.00"),
    ("Blended CAC",
     "DIVIDE([Total Marketing Spend], [Total Acquired Customers])", "€#,0.00"),
    ("Average Payback Months",
     "AVERAGE(fact_cac_payback[payback_period_months])", "0.0"),
    ("Average LTV to CAC",
     "AVERAGE(fact_cac_payback[ltv_to_cac_ratio])", "0.00x"),
    ("Cohort Count",
     "DISTINCTCOUNT(fact_cac_payback[cohort_month])", "#,0"),
    ("Cohort Size",
     "SUM(fact_cohort_metrics[cohort_size_customers])", "#,0"),
    ("Active Customers",
     "SUM(fact_cohort_metrics[active_customers])", "#,0"),
    ("Retention Rate",
     "AVERAGE(fact_cohort_metrics[retention_rate])", "0.0%"),
    ("Cumulative Revenue",
     "SUM(fact_cohort_metrics[cumulative_revenue])", "€#,0.00"),
    ("Cumulative Gross Profit",
     "SUM(fact_cohort_metrics[cumulative_gross_profit])", "€#,0.00"),
    ("Average LTV per Customer",
     "AVERAGE(fact_cohort_metrics[cumulative_ltv_per_customer])", "€#,0.00"),
    ("Average Revenue per Customer",
     "AVERAGE(fact_cohort_metrics[cumulative_arpu])", "€#,0.00"),
    ("Average CAC Payback LTV:CAC",
     "AVERAGE(fact_ltv_curves[cumulative_ltv_cac_ratio])", "0.00x"),
    ("Recovered Cohorts",
     "CALCULATE(DISTINCTCOUNT(fact_cac_payback[cac_payback_id]), "
     "fact_cac_payback[payback_status] = \"RECOVERED\")", "#,0"),
    ("At-Risk Cohorts",
     "CALCULATE(DISTINCTCOUNT(fact_cac_payback[cac_payback_id]), "
     "fact_cac_payback[payback_status] = \"AT_RISK\")", "#,0"),
]


# Only the actual single-column primary key for each physical table is
# marked as isKey. dim_channel.channel_name remains the relationship column,
# but channel_id is the sole model key. Views have no declared primary key.
TABLE_KEY_COLUMNS: dict[str, str] = {
    "dim_date": "date_key",
    "dim_channel": "channel_id",
    "dim_customer": "customer_id",
    "fact_cohort_metrics": "cohort_metric_id",
    "fact_cac_payback": "cac_payback_id",
    "fact_ltv_curves": "ltv_curve_id",
}


def validate_table_key_metadata() -> None:
    """Check that every declared model key exists exactly once."""
    for table_name, key_column in TABLE_KEY_COLUMNS.items():
        columns = TABLES.get(table_name)
        if columns is None:
            raise ValueError(f"Key metadata references unknown table: {table_name}")
        matches = [column[0] for column in columns if column[0] == key_column]
        if len(matches) != 1:
            raise ValueError(
                f"Expected exactly one key column {table_name}.{key_column}"
            )


def tmdl_column(table_name: str, name: str, data_type: str, summarize: str) -> str:
    key_line = (
        "\t\tisKey\n"
        if TABLE_KEY_COLUMNS.get(table_name) == name
        else ""
    )
    return (
        f"\tcolumn {name}\n"
        f"\t\tdataType: {data_type}\n"
        f"{key_line}"
        f"\t\tlineageTag: {new_lineage()}\n"
        f"\t\tsummarizeBy: {summarize}\n"
        f"\t\tsourceColumn: {name}\n"
    )


def m_partition(table_name: str, config: Any) -> str:
    host = str(config.MYSQL_HOST)
    port = int(config.MYSQL_PORT)
    server = f"{host}:{port}" if port != 3306 else host
    database = str(config.MYSQL_DATABASE)
    return (
        f"\tpartition {table_name} = m\n"
        "\t\tmode: import\n"
        "\t\tsource =\n"
        "\t\t\tlet\n"
        f'\t\t\t    Source = MySQL.Database("{server}", "{database}"),\n'
        f'\t\t\t    Data = Source{{[Schema="{database}",Item="{table_name}"]}}[Data]\n'
        "\t\t\tin\n"
        "\t\t\t    Data\n"
    )


def create_table_tmdl(table_name: str, columns: list[tuple[str, str, str]],
                      config: Any) -> str:
    body = [f"table {table_name}\n", f"\tlineageTag: {new_lineage()}\n\n"]
    for column in columns:
        body.append(tmdl_column(table_name, *column))
        body.append("\n")
    body.append("\n")
    body.append(m_partition(table_name, config))
    return "".join(body)


def create_measures_tmdl() -> str:
    lines = [f"table _Measures\n\tlineageTag: {new_lineage()}\n\n"]
    for name, expression, fmt in MEASURES:
        lines.extend([
            f"\tmeasure '{name}' = {expression}\n",
            f"\t\tformatString: {fmt}\n",
            f"\t\tlineageTag: {new_lineage()}\n\n",
        ])
    lines.extend([
        "\tcolumn HiddenColumn\n",
        "\t\tdataType: int64\n",
        "\t\tisHidden\n",
        f"\t\tlineageTag: {new_lineage()}\n",
        "\t\tsummarizeBy: none\n",
        "\t\tsourceColumn: [Value]\n\n",
        "\tpartition _Measures = calculated\n",
        "\t\tmode: import\n",
        "\t\tsource = { 0 }\n",
    ])
    return "".join(lines)


def create_relationships_tmdl() -> str:
    # Channel joins are string-based because schema.sql does not store channel_id
    # in the fact tables. Date joins use integer date keys.
    relationships = [
        ("dim_customer.first_order_date_key", "dim_date.date_key"),
        ("fact_cohort_metrics.cohort_start_date_key", "dim_date.date_key"),
        ("fact_cac_payback.cohort_start_date_key", "dim_date.date_key"),
        ("dim_customer.acquisition_channel", "dim_channel.channel_name"),
        ("fact_cohort_metrics.acquisition_channel", "dim_channel.channel_name"),
        ("fact_cac_payback.acquisition_channel", "dim_channel.channel_name"),
        ("fact_ltv_curves.acquisition_channel", "dim_channel.channel_name"),
        ("vw_cac_payback_summary.acquisition_channel", "dim_channel.channel_name"),
        ("vw_cohort_retention_ltv.acquisition_channel", "dim_channel.channel_name"),
        ("vw_channel_unit_economics.acquisition_channel", "dim_channel.channel_name"),
    ]
    return "".join(
        f"relationship {new_lineage()}\n"
        f"\tfromColumn: {from_col}\n"
        f"\ttoColumn: {to_col}\n\n"
        for from_col, to_col in relationships
    )


# ---------------------------------------------------------------------------
# Report definition (legacy PBIR report format, following the proven
# report.json layout used by the working project generator).
# ---------------------------------------------------------------------------

def legacy_container(x: int, y: int, width: int, height: int,
                     z: int, tab: int, visual_config: dict[str, Any]) -> dict[str, Any]:
    return {
        "x": x, "y": y, "z": z, "width": width, "height": height,
        "tabOrder": tab,
        "config": json.dumps(visual_config, separators=(",", ":")),
        "filters": "[]",
    }


def measure_select(table_alias: str, measure_name: str) -> dict[str, Any]:
    return {
        "Measure": {
            "Expression": {"SourceRef": {"Source": table_alias}},
            "Property": measure_name,
        },
        "Name": f"_Measures.{measure_name}",
    }


def column_select(alias: str, table: str, column: str) -> dict[str, Any]:
    return {
        "Column": {
            "Expression": {"SourceRef": {"Source": alias}},
            "Property": column,
        },
        "Name": f"{table}.{column}",
    }


def build_report_visuals() -> list[dict[str, Any]]:
    visuals: list[dict[str, Any]] = []

    title_cfg = {
        "name": "cac_ltv_title",
        "layouts": [{"id": 0, "position": {
            "x": 20, "y": 12, "z": 1000, "width": 1240,
            "height": 58, "tabOrder": 1}}],
        "singleVisual": {
            "visualType": "textbox",
            "objects": {"general": [{"properties": {"paragraphs": [
                {"textRuns": [{
                    "value": "Customer Acquisition, CAC Payback & LTV Cohort Engine",
                    "textStyle": {"fontWeight": "bold", "fontSize": "19pt",
                                  "color": "#1B365D"}
                }]},
                {"textRuns": [{
                    "value": "Acquisition efficiency • Cohort retention • Customer lifetime value",
                    "textStyle": {"fontSize": "10pt", "color": "#555555"}
                }]}
            ]}}]},
        },
    }
    visuals.append(legacy_container(20, 12, 1240, 58, 1000, 1, title_cfg))

    # Core metric cards. Card visual queries are generated in the same legacy
    # query shape as the working reference project.
    card_specs = [
        ("Total Acquired Customers", 20, 85, 290),
        ("Blended CAC", 335, 85, 290),
        ("Average Payback Months", 650, 85, 290),
        ("Average LTV to CAC", 965, 85, 295),
    ]
    for index, (measure, x, y, width) in enumerate(card_specs, start=2):
        cfg = {
            "name": f"vis_card_{index}",
            "layouts": [{"id": 0, "position": {
                "x": x, "y": y, "z": index * 1000, "width": width,
                "height": 105, "tabOrder": index}}],
            "singleVisual": {
                "visualType": "card",
                "projections": {"Data": [{
                    "queryRef": f"_Measures.{measure}", "active": True
                }]},
                "prototypeQuery": {
                    "Version": 2,
                    "From": [{"Name": "m", "Entity": "_Measures", "Type": 0}],
                    "Select": [measure_select("m", measure)],
                },
                "drillFilterOtherVisuals": True,
            },
        }
        visuals.append(legacy_container(x, y, width, 105, index * 1000, index, cfg))

    # Retention by month since acquisition.
    retention_cfg = {
        "name": "vis_retention_by_month",
        "layouts": [{"id": 0, "position": {
            "x": 20, "y": 215, "z": 6000, "width": 600,
            "height": 440, "tabOrder": 6}}],
        "singleVisual": {
            "visualType": "lineChart",
            "projections": {
                "Category": [{"queryRef": "fact_cohort_metrics.months_since_acquisition"}],
                "Y": [{"queryRef": "_Measures.Retention Rate"}],
            },
            "prototypeQuery": {
                "Version": 2,
                "From": [
                    {"Name": "f", "Entity": "fact_cohort_metrics", "Type": 0},
                    {"Name": "m", "Entity": "_Measures", "Type": 0},
                ],
                "Select": [
                    column_select("f", "fact_cohort_metrics", "months_since_acquisition"),
                    measure_select("m", "Retention Rate"),
                ],
            },
            "drillFilterOtherVisuals": True,
        },
    }
    visuals.append(legacy_container(20, 215, 600, 440, 6000, 6, retention_cfg))

    # CAC by channel.
    cac_cfg = {
        "name": "vis_cac_by_channel",
        "layouts": [{"id": 0, "position": {
            "x": 645, "y": 215, "z": 7000, "width": 615,
            "height": 440, "tabOrder": 7}}],
        "singleVisual": {
            "visualType": "clusteredBarChart",
            "projections": {
                "Category": [{"queryRef": "dim_channel.channel_name"}],
                "Y": [{"queryRef": "_Measures.Blended CAC"}],
            },
            "prototypeQuery": {
                "Version": 2,
                "From": [
                    {"Name": "c", "Entity": "dim_channel", "Type": 0},
                    {"Name": "m", "Entity": "_Measures", "Type": 0},
                ],
                "Select": [
                    column_select("c", "dim_channel", "channel_name"),
                    measure_select("m", "Blended CAC"),
                ],
            },
            "drillFilterOtherVisuals": True,
        },
    }
    visuals.append(legacy_container(645, 215, 615, 440, 7000, 7, cac_cfg))
    return visuals


def create_report(report_dir: Path, project_name: str) -> int:
    report_dir.mkdir(parents=True, exist_ok=True)
    write_json(report_dir / "definition.pbir", {
        "version": "1.0",
        "datasetReference": {
            "byPath": {"path": f"../{project_name}.SemanticModel"},
            "byConnection": None,
        },
    })
    visuals = build_report_visuals()
    # Match the report-level PBIR-Legacy structure from a Power BI Desktop
    # project that opens successfully. The theme metadata is significant:
    # baseTheme.type is numeric and the version belongs in "version".
    report_payload = {
        "config": json.dumps({
            "version": "5.55",
            "themeCollection": {
                "baseTheme": {
                    "name": "CY24SU06",
                    "version": "5.55",
                    "type": 2,
                }
            },
            "activeSectionIndex": 0,
            "defaultDrillFilterOtherVisuals": True,
        }, separators=(",", ":")),
        "layoutOptimization": 0,
        "sections": [{
            "id": 0,
            "name": "ExecutiveOverview",
            "displayName": "Executive Overview",
            "filters": "[]",
            "ordinal": 0,
            "visualContainers": visuals,
            "config": "{}",
            "displayOption": 1,
            "width": 1280,
            "height": 720,
        }],
    }
    write_json(report_dir / "report.json", report_payload)
    return len(visuals)


# ---------------------------------------------------------------------------
# Validation, safe replacement, and orchestration
# ---------------------------------------------------------------------------

def validate_configured_inputs(config: Any) -> None:
    if not str(config.PBIP_PROJECT_NAME).strip():
        raise ValueError("PBIP_PROJECT_NAME cannot be empty.")
    if not str(config.MYSQL_DATABASE).strip():
        raise ValueError("MYSQL_DATABASE cannot be empty.")
    if int(config.MYSQL_PORT) <= 0 or int(config.MYSQL_PORT) > 65535:
        raise ValueError("MYSQL_PORT must be between 1 and 65535.")


def backup_existing(path: Path) -> Path:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = path.with_name(f"{path.name}.backup_{stamp}")
    suffix = 1
    while backup.exists():
        backup = path.with_name(f"{path.name}.backup_{stamp}_{suffix}")
        suffix += 1
    shutil.move(str(path), str(backup))
    return backup


def scaffold(*, force: bool = False, dry_run: bool = False) -> ScaffoldResult:
    project_root, config = load_config()
    validate_configured_inputs(config)
    validate_table_key_metadata()

    if hasattr(config, "ensure_directories"):
        config.ensure_directories()

    output_dir = Path(config.PBIP_DIR).resolve()
    project_name = str(config.PBIP_PROJECT_NAME)
    pbip_file = output_dir / f"{project_name}.pbip"
    semantic_dir = output_dir / f"{project_name}.SemanticModel"
    report_dir = output_dir / f"{project_name}.Report"

    if not output_dir.is_relative_to(project_root):
        raise ValueError(
            f"Refusing to write outside project root. PBIP_DIR={output_dir}"
        )

    existing = [p for p in (pbip_file, semantic_dir, report_dir) if p.exists()]
    if existing and not force:
        paths = "\n".join(f"  - {p}" for p in existing)
        raise FileExistsError(
            "A PBIP artifact already exists. No files were changed.\n"
            f"{paths}\nRun with --force to create timestamped backups and regenerate."
        )

    if dry_run:
        print("DRY RUN — no files will be written.")
        print(f"Project root:       {project_root}")
        print(f"PBIP output:        {output_dir}")
        print(f"Project name:       {project_name}")
        print(f"MySQL database:     {config.MYSQL_DATABASE}")
        print(f"Semantic tables:    {len(TABLES) + 1}")
        print(f"DAX measures:       {len(MEASURES)}")
        print("Existing artifacts:", len(existing))
        return ScaffoldResult(pbip_file, semantic_dir, report_dir,
                              len(TABLES) + 1, len(MEASURES), 7)

    output_dir.mkdir(parents=True, exist_ok=True)
    backups: list[Path] = []
    try:
        for path in existing:
            backups.append(backup_existing(path))

        # PBIP entry point.
        write_json(pbip_file, {
            "version": "1.0",
            "artifacts": [{"report": {"path": f"{project_name}.Report"}}],
            "settings": {"enableAutoRecovery": True},
        })

        # Semantic model metadata.
        definition_dir = semantic_dir / "definition"
        tables_dir = definition_dir / "tables"
        write_json(semantic_dir / "definition.pbism", {
            "version": "4.0",
            "settings": {},
        })
        write_text(definition_dir / "database.tmdl",
                   "database\n\tcompatibilityLevel: 1567\n")

        model_refs = "\n".join(f"ref table {name}" for name in TABLES)
        model_refs += "\nref table _Measures\n"
        model_tmdl = (
            "model Model\n"
            "\tculture: en-US\n"
            "\tdefaultPowerBIDataSourceVersion: powerBI_V3\n"
            "\tsourceQueryCulture: en-US\n"
            "\tdataAccessOptions\n"
            "\t\tlegacyRedirects\n"
            "\t\treturnErrorValuesAsNull\n\n"
            f"{model_refs}\n"
        )
        write_text(definition_dir / "model.tmdl", model_tmdl)

        for table_name, columns in TABLES.items():
            write_text(
                tables_dir / f"{table_name}.tmdl",
                create_table_tmdl(table_name, columns, config),
            )
        write_text(tables_dir / "_Measures.tmdl", create_measures_tmdl())
        write_text(definition_dir / "relationships.tmdl",
                   create_relationships_tmdl())

        visual_count = create_report(report_dir, project_name)

        # Basic structural checks catch incomplete output before handoff.
        required_files = [
            pbip_file,
            semantic_dir / "definition.pbism",
            definition_dir / "model.tmdl",
            definition_dir / "relationships.tmdl",
            tables_dir / "_Measures.tmdl",
            report_dir / "definition.pbir",
            report_dir / "report.json",
        ]
        missing = [str(path) for path in required_files if not path.is_file()]
        if missing:
            raise RuntimeError("Generation incomplete; missing:\n" + "\n".join(missing))

        # Parse generated JSON files to catch serialization or truncation errors.
        for json_file in (pbip_file, semantic_dir / "definition.pbism",
                          report_dir / "definition.pbir", report_dir / "report.json"):
            json.loads(json_file.read_text(encoding="utf-8"))

    except Exception:
        # Keep a failed partial generation out of the way. Restore prior output
        # where possible so a failed run does not destroy the previous project.
        for path in (semantic_dir, report_dir, pbip_file):
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            elif path.exists():
                path.unlink()
        for backup in backups:
            if backup.exists():
                shutil.move(str(backup), str(backup.with_name(
                    backup.name.split(".backup_")[0]
                )))
        raise

    print("Power BI PBIP project generated successfully.")
    print(f"PBIP file:          {pbip_file}")
    print(f"Semantic model:     {semantic_dir}")
    print(f"Report:             {report_dir}")
    print(f"Tables/views:       {len(TABLES)}")
    print(f"Measures:           {len(MEASURES)}")
    print(f"Report visuals:     {visual_count}")
    if backups:
        print("Backups created:")
        for backup in backups:
            print(f"  {backup}")
    print("Next: open the .pbip file in Power BI Desktop, configure/verify the "
          "MySQL connector credentials, refresh, and validate the model.")
    return ScaffoldResult(pbip_file, semantic_dir, report_dir,
                          len(TABLES) + 1, len(MEASURES), visual_count)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate the complete CAC/LTV Power BI PBIP project."
    )
    parser.add_argument(
        "--force", action="store_true",
        help="Back up existing PBIP artifacts before regenerating them.",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Show the planned output without creating or changing files.",
    )
    args = parser.parse_args()
    try:
        scaffold(force=args.force, dry_run=args.dry_run)
    except (FileNotFoundError, FileExistsError, ImportError, RuntimeError,
            ValueError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
