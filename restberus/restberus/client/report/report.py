import csv
import io
import statistics
from collections import defaultdict
from typing import Any, Final

from restberus.common.models.experiment_report import ExperimentReport

__all__ = [
    "format_report_csv",
    "format_aggregate_report_csv",
]


REPORT_HEADERS: Final[list[str]] = [
    "system",
    "api",
    "tool",
    "run",
    "interactions",
    "2XX",
    "4XX",
    "5XX",
    "400",
    "401",
    "403",
    "404",
    "500",
    "503",
    "504",
    "unique_5XX",
    "downstream_unique_5XX",
    "target_unique_5XX",
    "hidden_unique_5XX",
    "covered_operations",
    "branch_coverage",
    "line_coverage",
    "method_coverage",
    "area_2XX",
    "area_4XX",
    "area_5XX",
    "area_400",
    "area_401",
    "area_403",
    "area_500",
    "area_503",
    "area_504",
    "area_unique_5XX",
    "area_downstream_unique_5XX",
    "area_target_unique_5XX",
    "area_covered_operations",
    "area_branch_coverage",
    "area_line_coverage",
    "area_method_coverage",
]

NON_UNIQUE_STATUS_CODES: Final[set[str]] = {
    "2XX",
    "4XX",
    "5XX",
    "400",
    "401",
    "403",
    "404",
    "500",
    "503",
    "504",
}


def format_report_csv(report: ExperimentReport) -> str:
    """Format the experiment report as a CSV string with one row per run."""
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=REPORT_HEADERS,
        delimiter=",",
        quotechar='"',
        quoting=csv.QUOTE_MINIMAL,
    )
    writer.writeheader()

    sorted_runs = sorted(
        report.runs,
        key=lambda r: (r.api_id.system, r.api_id.chart, r.tool_name, r.id),
    )

    for run in sorted_runs:
        row = _extract_run_metrics(run)
        row = _round_float_values(row)
        writer.writerow(row)

    return buffer.getvalue()


def format_aggregate_report_csv(report: ExperimentReport) -> str | None:
    """Format an aggregate report with average and variance across repetitions."""
    if not report.runs:
        return None

    groups = defaultdict(list)
    for run in report.runs:
        metrics = _extract_run_metrics(run)
        key = (metrics["system"], metrics["api"], metrics["tool"])
        groups[key].append(metrics)

    if max(len(g) for g in groups.values()) <= 1:
        return None

    metrics_to_aggregate = [m for m in REPORT_HEADERS[5:] if m not in NON_UNIQUE_STATUS_CODES]
    fieldnames = ["system", "api", "tool", "runs"]
    for m in metrics_to_aggregate:
        fieldnames.extend([f"{m}_avg", f"{m}_var"])

    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=fieldnames,
        delimiter=",",
        quotechar='"',
        quoting=csv.QUOTE_MINIMAL,
    )
    writer.writeheader()

    for system, api, tool in sorted(groups.keys()):
        group_runs = groups[(system, api, tool)]
        row = {
            "system": system,
            "api": api,
            "tool": tool,
            "runs": len(group_runs),
        }
        for m in metrics_to_aggregate:
            values = [run[m] for run in group_runs]
            avg = statistics.mean(values)
            var = statistics.variance(values) if len(values) > 1 else 0.0
            row[f"{m}_avg"] = round(avg, 4)
            row[f"{m}_var"] = round(var, 4)

        row = _round_float_values(row)
        writer.writerow(row)

    return buffer.getvalue()


def _extract_run_metrics(run: Any) -> dict[str, Any]:
    interactions = run.interactions
    coverage = run.coverage
    code_coverage = run.code_coverage

    return {
        "system": run.api_id.system,
        "api": run.api_id.chart,
        "tool": run.tool_name,
        "run": run.id,
        "interactions": interactions.count,
        "2XX": interactions.requests_2xx,
        "4XX": interactions.requests_4xx,
        "5XX": interactions.requests_5xx,
        "400": interactions.requests_400,
        "401": interactions.requests_401,
        "403": interactions.requests_403,
        "404": interactions.requests_404,
        "500": interactions.requests_500,
        "503": interactions.requests_503,
        "504": interactions.requests_504,
        "unique_5XX": run.unique_faults_5xx,
        "downstream_unique_5XX": run.downstream_unique_faults_5xx,
        "target_unique_5XX": run.target_unique_faults_5xx,
        "hidden_unique_5XX": run.hidden_unique_faults_5xx,
        "covered_operations": coverage.operation_coverage_count,
        "branch_coverage": code_coverage.branch_coverage or 0.0,
        "line_coverage": code_coverage.line_coverage or 0.0,
        "method_coverage": code_coverage.method_coverage or 0.0,
        "area_2XX": run.auc_metrics.area_2xx,
        "area_4XX": run.auc_metrics.area_4xx,
        "area_5XX": run.auc_metrics.area_5xx,
        "area_400": run.auc_metrics.area_400,
        "area_401": run.auc_metrics.area_401,
        "area_403": run.auc_metrics.area_403,
        "area_500": run.auc_metrics.area_500,
        "area_503": run.auc_metrics.area_503,
        "area_504": run.auc_metrics.area_504,
        "area_unique_5XX": run.auc_metrics.area_unique_5xx,
        "area_downstream_unique_5XX": run.auc_metrics.area_downstream_unique_5xx,
        "area_target_unique_5XX": run.auc_metrics.area_target_unique_5xx,
        "area_covered_operations": run.auc_metrics.area_covered_operations,
        "area_branch_coverage": run.auc_metrics.area_branch_coverage,
        "area_line_coverage": run.auc_metrics.area_line_coverage,
        "area_method_coverage": run.auc_metrics.area_method_coverage,
    }


def _round_float_values(data: dict[Any, Any], decimals: int = 4) -> dict:
    return {k: round(v, decimals) if isinstance(v, float) else v for k, v in data.items()}
