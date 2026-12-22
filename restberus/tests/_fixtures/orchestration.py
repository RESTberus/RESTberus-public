"""Shared helpers for orchestration tests.

The two builder functions return mock dicts with the same 9 collaborators that
were previously duplicated across the orchestration test files. They differ
only in whether ``helm`` is sync (``MagicMock``) or async (``AsyncMock``):

- ``experiment_manager`` tests use the sync variant - the executor/reporter
  never await helm methods.
- ``run_manager`` tests use the async variant - RunManager awaits helm.

Builder functions (rather than fixtures) keep ruff happy: each conftest wraps
the builder in its own ``mock_deps`` fixture without shadowing imports.

Fixtures returned by these builders must stay function-scoped: several tests
assert mock identity (e.g. ``mock_deps["foo"].method.called``) after wiring
the same mock into the SUT. Widening to session scope would break that.

The ``build_*`` SUT helpers below are the single source of truth for the
collaborator wiring that was previously copy-pasted across the orchestration
test files. ``settings`` stays a required arg so callers can pass the
non-default settings their SUT needs.
"""

from unittest.mock import AsyncMock, MagicMock

from restberus.server.experiment.context import ExperimentContext
from restberus.server.experiment.execution import ExperimentExecutor
from restberus.server.experiment.reporting import ExperimentReporter
from restberus.server.run.run_manager import RunManager


def build_orchestration_deps_sync_helm() -> dict:
    return {
        "helm": MagicMock(),
        "k8s": AsyncMock(),
        "tool": AsyncMock(),
        "coverage": AsyncMock(),
        "traffic": AsyncMock(),
        "trace": AsyncMock(),
        "pod_logs": AsyncMock(),
        "api": AsyncMock(),
        "telemetry_repo": AsyncMock(),
        "run_repo": AsyncMock(),
        "report_repo": AsyncMock(),
    }


def build_orchestration_deps_async_helm() -> dict:
    deps = build_orchestration_deps_sync_helm()
    deps["helm"] = AsyncMock()
    return deps


def _collaborator_kwargs(mock_deps) -> dict:
    """Map the mock_deps dict keys to the SUT constructor kwarg names.

    Single source of truth for the wiring shared by ExperimentExecutor,
    ExperimentReporter, and RunManager.
    """
    return {
        "helm_manager": mock_deps["helm"],
        "k8s_waiter": mock_deps["k8s"],
        "tool_manager": mock_deps["tool"],
        "code_coverage_collector": mock_deps["coverage"],
        "traffic_log_collector": mock_deps["traffic"],
        "trace_collector": mock_deps["trace"],
        "pod_log_collector": mock_deps["pod_logs"],
        "api_manager": mock_deps["api"],
        "telemetry_repo": mock_deps["telemetry_repo"],
        "experiment_run_repo": mock_deps["run_repo"],
    }


def build_context(mock_deps, settings) -> ExperimentContext:
    return ExperimentContext(
        settings=settings,
        report_repo=mock_deps["report_repo"],
        **_collaborator_kwargs(mock_deps),
    )


def build_executor(mock_deps, settings) -> ExperimentExecutor:
    return ExperimentExecutor(build_context(mock_deps, settings))


def build_reporter(mock_deps, settings) -> ExperimentReporter:
    return ExperimentReporter(build_context(mock_deps, settings))


def build_run_manager(mock_deps, settings, run) -> RunManager:
    return RunManager(settings=settings, run=run, **_collaborator_kwargs(mock_deps))


def setup_reporter_mocks(
    mock_deps,
    *,
    exp,
    runs,
    traffic=None,
    coverage=None,
    oas=None,
    traffic_count=100,
    time_span=60,
):
    """Wire the common reporter mock setup.

    Defaults match the values used across the reporter test suite (100 traffic
    entries, 60s time span). Override individual fields for tests that need
    different telemetry shapes.
    """
    mock_deps["run_repo"].get_experiment.return_value = exp
    mock_deps["run_repo"].count_runs_for_experiment.return_value = len(runs)
    mock_deps["run_repo"].list_runs_for_experiment.return_value = list(runs)

    mock_deps["telemetry_repo"].count_traffic_for_runs.return_value = {
        run.id: (traffic_count, float(time_span)) for run in runs
    }

    if traffic is not None:
        mock_deps["telemetry_repo"].get_traffic_entries_for_run.return_value = traffic
    if coverage is not None:
        mock_deps["telemetry_repo"].get_coverage_samples_for_run.return_value = coverage
    if oas is not None:
        mock_deps["api"].get_oas.return_value = oas
