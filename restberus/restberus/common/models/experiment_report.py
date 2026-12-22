from pydantic import BaseModel

from .base import BaseExperiment, BaseRun

__all__ = [
    "RunInteractions",
    "RunCodeCoverage",
    "ExperimentReport",
    "RunSummary",
]


class RunInteractions(BaseModel):
    """Metrics about requests made during a run."""

    count: int
    requests_2xx: int = 0
    requests_4xx: int = 0
    requests_5xx: int = 0
    requests_400: int = 0
    requests_401: int = 0
    requests_403: int = 0
    requests_404: int = 0
    requests_500: int = 0
    requests_503: int = 0
    requests_504: int = 0


class RunOperationCoverage(BaseModel):
    """Metrics about API operation coverage during a run."""

    operation_coverage_count: int
    operation_coverage_percentage: float
    total_operations: int


class RunCodeCoverage(BaseModel):
    """Code coverage metrics."""

    branch_coverage: float | None = None
    line_coverage: float | None = None
    method_coverage: float | None = None


class RunAUCMetrics(BaseModel):
    """AUC metrics for a run."""

    area_2xx: float
    area_4xx: float
    area_5xx: float
    area_400: float
    area_401: float
    area_403: float
    area_404: float
    area_500: float
    area_503: float
    area_504: float
    area_unique_5xx: float
    area_downstream_unique_5xx: float = 0.0
    area_target_unique_5xx: float = 0.0
    area_covered_operations: float
    area_branch_coverage: float
    area_line_coverage: float
    area_method_coverage: float


class RunSummary(BaseRun):
    """Per-run metrics summary for reports."""

    interactions: RunInteractions
    coverage: RunOperationCoverage
    unique_faults_5xx: int
    downstream_unique_faults_5xx: int = 0
    target_unique_faults_5xx: int = 0
    hidden_unique_faults_5xx: int = 0

    code_coverage: RunCodeCoverage
    total_requests: int
    auc_metrics: RunAUCMetrics


class ExperimentReport(BaseExperiment):
    """A detailed report for an experiment, including all runs and metrics."""

    total_runs: int
    total_valid_runs: int
    runs: list[RunSummary]
