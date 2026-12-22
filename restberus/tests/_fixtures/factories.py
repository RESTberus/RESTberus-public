import time
from unittest.mock import MagicMock

from restberus.common.models.base import APIId
from restberus.common.models.enums import ExperimentStatus, RunStatus
from restberus.common.models.experiment_report import (
    RunAUCMetrics,
    RunCodeCoverage,
    RunInteractions,
    RunOperationCoverage,
    RunSummary,
)
from restberus.server.deployment.deployment_config import (
    ApiConfig,
    DeploymentConfig,
)
from restberus.server.experiment.experiment import Experiment, ExperimentConfig
from restberus.server.run.run import Run
from restberus.server.telemetry.telemetry import (
    AggregatedMetrics,
    CodeCoveragePercentage,
    CodeCoverageSample,
    TrafficEntry,
)


def default_experiment_config(
    *,
    tools=None,
    api_ids=None,
    interaction_budget=1000,
    max_parallel_runs=2,
    runs_per_combination=1,
    seed=42,
) -> ExperimentConfig:
    """Build the standard `ExperimentConfig` used across the test suite."""
    return ExperimentConfig(
        tools=tools if tools is not None else ["restler"],
        api_ids=api_ids if api_ids is not None else [APIId.from_str("train-ticket/service")],
        interaction_budget=interaction_budget,
        max_parallel_runs=max_parallel_runs,
        runs_per_combination=runs_per_combination,
        seed=seed,
    )


def create_dummy_experiment(exp_id="exp-1", name="Test Experiment"):
    return Experiment(
        id=exp_id,
        name=name,
        status=ExperimentStatus.PENDING,
        config=default_experiment_config(),
        started_at=int(time.time()),
        runs=[],
    )


def create_dummy_run(run_id="run-1", exp_id="exp-1", status=RunStatus.PENDING):
    return Run(
        id=run_id,
        experiment_id=exp_id,
        tool_name="restler",
        api_id=APIId.from_str("train-ticket/service"),
        namespace="test-ns",
        repetition=0,
        status=status,
        interaction_budget=1000,
        deployment_config=default_deployment_config(),
        started_at=int(time.time()),
    )


def default_deployment_config(*, api=None, auth=None):
    """Build a `DeploymentConfig` with sensible defaults.

    `auth` defaults to `None` (no-auth is the majority case across tests).
    Pass a custom `AuthConfig` to exercise the auth-injection path.
    """
    return DeploymentConfig(
        api=api or ApiConfig(service_name="service", port=80, base_path="/"),
        auth=auth,
    )


def make_coverage_sample(
    timestamp=1000,
    covered_branches=5,
    missed_branches=5,
    covered_lines=6,
    missed_lines=4,
    covered_methods=7,
    missed_methods=3,
    service_name="test-service",
):
    return CodeCoverageSample(
        timestamp=timestamp,
        covered_branches=covered_branches,
        missed_branches=missed_branches,
        covered_lines=covered_lines,
        missed_lines=missed_lines,
        covered_methods=covered_methods,
        missed_methods=missed_methods,
        service_name=service_name,
    )


def make_traffic_entry(
    *,
    method="GET",
    path="/",
    status=200,
    res_body="",
    timestamp=0,
    service_name="test-service",
    request_id="r1",
):
    """Build a TrafficEntry instance."""
    return TrafficEntry(
        method=method,
        path=path,
        status=status,
        res_body=res_body,
        timestamp=timestamp,
        service_name=service_name,
        request_id=request_id,
    )


def make_mock_traffic_entries(count=100, status=200, timestamp=1000):
    """Build a list of MagicMock traffic entries for reporter tests."""
    if callable(timestamp):
        return [MagicMock(status=status, timestamp=timestamp(i)) for i in range(count)]
    return [MagicMock(status=status, timestamp=timestamp) for _ in range(count)]


_DEFAULT_AUC_FIELDS = {
    "area_2xx": 0.0,
    "area_4xx": 0.0,
    "area_5xx": 0.0,
    "area_400": 0.0,
    "area_401": 0.0,
    "area_403": 0.0,
    "area_404": 0.0,
    "area_500": 0.0,
    "area_503": 0.0,
    "area_504": 0.0,
    "area_covered_operations": 0.0,
    "area_unique_5xx": 0.0,
    "area_branch_coverage": 0.0,
    "area_line_coverage": 0.0,
    "area_method_coverage": 0.0,
}


def make_run_auc_metrics(**overrides):
    fields = {**_DEFAULT_AUC_FIELDS, **overrides}
    return RunAUCMetrics(**fields)


def make_run_summary(
    *,
    run_id="run-1",
    exp_id="exp-1",
    api_id="train-ticket/service",
    tool_name="restler",
    repetition=0,
    status=RunStatus.COMPLETED,
    interactions_count=100,
    coverage_pct=50.0,
    auc_metrics=None,
):
    """Build a `RunSummary` for report-persistence and read-time tests."""
    return RunSummary(
        id=run_id,
        experiment_id=exp_id,
        api_id=APIId.from_str(api_id),
        tool_name=tool_name,
        repetition=repetition,
        status=status,
        interactions=RunInteractions(
            count=interactions_count,
            requests_2xx=80,
            requests_4xx=20,
            requests_404=20,
        ),
        coverage=RunOperationCoverage(
            operation_coverage_count=5,
            operation_coverage_percentage=coverage_pct,
            total_operations=10,
        ),
        unique_faults_5xx=2,
        downstream_unique_faults_5xx=0,
        code_coverage=RunCodeCoverage(branch_coverage=0.5, line_coverage=0.6, method_coverage=0.7),
        total_requests=interactions_count,
        auc_metrics=auc_metrics if auc_metrics is not None else make_run_auc_metrics(area_2xx=1.0),
    )


def make_aggregated_metrics(
    *,
    total_requests=100,
    requests_2xx=80,
    requests_4xx=10,
    requests_5xx=10,
    requests_400=5,
    requests_401=0,
    requests_403=0,
    requests_404=0,
    requests_500=5,
    requests_503=0,
    requests_504=0,
    operation_coverage_count=5,
    operation_coverage_percentage=50.0,
    total_operations=10,
    unique_faults_5xx=2,
    downstream_unique_faults_5xx=0,
    branch_coverage=0.5,
    line_coverage=0.6,
    method_coverage=0.7,
):
    return AggregatedMetrics(
        total_requests=total_requests,
        requests_2xx=requests_2xx,
        requests_4xx=requests_4xx,
        requests_5xx=requests_5xx,
        requests_400=requests_400,
        requests_401=requests_401,
        requests_403=requests_403,
        requests_404=requests_404,
        requests_500=requests_500,
        requests_503=requests_503,
        requests_504=requests_504,
        operation_coverage_count=operation_coverage_count,
        operation_coverage_percentage=operation_coverage_percentage,
        total_operations=total_operations,
        unique_faults_5xx=unique_faults_5xx,
        downstream_unique_faults_5xx=downstream_unique_faults_5xx,
        code_coverage=CodeCoveragePercentage(
            branch_coverage=branch_coverage,
            line_coverage=line_coverage,
            method_coverage=method_coverage,
        ),
    )
