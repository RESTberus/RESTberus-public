from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns

from restberus.common.models.experiment_report import ExperimentReport


def _build_run_rows(runs: list[Any]) -> list[dict[str, Any]]:
    """Build the per-run records used to construct the plotting dataframe."""
    data = []
    for run in runs:
        data.append(
            {
                "api": run.api_id.chart,
                "tool": run.tool_name,
                "2XX": run.interactions.requests_2xx,
                "4XX": run.interactions.requests_4xx,
                "5XX": run.interactions.requests_5xx,
                "unique_5XX": run.unique_faults_5xx,
                "downstream_unique_5XX": run.downstream_unique_faults_5xx,
                "target_unique_5XX": run.target_unique_faults_5xx,
                "line_coverage": run.code_coverage.line_coverage,
                "branch_coverage": run.code_coverage.branch_coverage,
                "covered_operations": run.coverage.operation_coverage_count,
                "area_line_coverage": run.auc_metrics.area_line_coverage,
                "area_covered_operations": run.auc_metrics.area_covered_operations,
                "area_unique_5XX": run.auc_metrics.area_unique_5xx,
                "area_downstream_unique_5XX": run.auc_metrics.area_downstream_unique_5xx,
                "area_target_unique_5XX": run.auc_metrics.area_target_unique_5xx,
            }
        )
    return data


def _save_barplot(
    report_dir: Path,
    df: pd.DataFrame,
    *,
    y: str,
    title: str,
    ylabel: str,
    filename: str,
    api_order: list[Any],
    tool_order: list[Any],
    ext: str,
) -> None:
    """Render one grouped bar chart (tool per API) and write it to the report directory."""
    plt.figure(figsize=(12, 6))
    ax = sns.barplot(data=df, x="api", y=y, hue="tool", order=api_order, hue_order=tool_order)
    plt.title(title, pad=20)
    plt.ylabel(ylabel)
    sns.move_legend(ax, "upper left", bbox_to_anchor=(1, 1))
    plt.tight_layout()
    plt.savefig(report_dir / f"{filename}.{ext}", bbox_inches="tight")
    plt.close()


def generate_graphs(report_dir: Path, report: ExperimentReport, as_svg: bool = False) -> None:
    """Generate performance comparison graphs for the experiment report."""
    if not report.runs:
        return

    df = pd.DataFrame(_build_run_rows(report.runs))
    if df.empty:
        return

    api_order = sorted(df["api"].unique())
    tool_order = sorted(df["tool"].unique())

    ext = "svg" if as_svg else "png"

    # Set aesthetics
    sns.set_theme(style="whitegrid")

    def plot(y: str, title: str, ylabel: str, filename: str) -> None:
        """Plot one metric using the shared figure settings for this report."""
        _save_barplot(
            report_dir,
            df,
            y=y,
            title=title,
            ylabel=ylabel,
            filename=filename,
            api_order=api_order,
            tool_order=tool_order,
            ext=ext,
        )

    # 1. Coverage Comparison (Line Coverage)
    plot(
        "line_coverage",
        "Line Coverage Comparison per Tool and API",
        "Line Coverage",
        "coverage_comparison",
    )
    # 2. Fault Detection (Unique 5XX)
    plot(
        "unique_5XX",
        "Unique 5XX Faults Found per Tool and API",
        "Unique 5XX Faults",
        "fault_detection_5XX",
    )
    # 3. Downstream Fault Detection (Unique 5XX originating in a non-target service)
    plot(
        "downstream_unique_5XX",
        "Downstream Unique 5XX Faults Found per Tool and API",
        "Downstream Unique 5XX Faults",
        "fault_detection_downstream_5XX",
    )
    # 3b. Target Fault Detection (Unique 5XX originating in the target service)
    plot(
        "target_unique_5XX",
        "Target Unique 5XX Faults Found per Tool and API",
        "Target Unique 5XX Faults",
        "fault_detection_target_5XX",
    )
    # 4. Operation Coverage
    plot(
        "covered_operations",
        "Covered Operations Comparison per Tool and API",
        "Covered Operations",
        "operation_coverage",
    )
    # 5. Operation Coverage AUC (Efficiency)
    plot(
        "area_covered_operations",
        "Operation Coverage AUC (Efficiency) Comparison",
        "Area Under Operation Coverage Curve",
        "operation_coverage_efficiency",
    )
    # 6. Coverage AUC (Efficiency)
    plot(
        "area_line_coverage",
        "Coverage AUC (Efficiency) Comparison",
        "Area Under Line Coverage Curve",
        "coverage_efficiency",
    )
    # 7. Unique 5XX Fault Discovery AUC (Efficiency)
    plot(
        "area_unique_5XX",
        "Unique 5XX Fault Discovery AUC (Efficiency) Comparison",
        "Area Under Unique 5XX Curve",
        "unique_5xx_auc_efficiency",
    )
    # 7b. Downstream Unique 5XX Fault Discovery AUC (Efficiency)
    plot(
        "area_downstream_unique_5XX",
        "Downstream Unique 5XX Fault Discovery AUC (Efficiency) Comparison",
        "Area Under Downstream Unique 5XX Curve",
        "downstream_unique_5xx_auc_efficiency",
    )
    # 7c. Target Unique 5XX Fault Discovery AUC (Efficiency)
    plot(
        "area_target_unique_5XX",
        "Target Unique 5XX Fault Discovery AUC (Efficiency) Comparison",
        "Area Under Target Unique 5XX Curve",
        "target_unique_5xx_auc_efficiency",
    )
