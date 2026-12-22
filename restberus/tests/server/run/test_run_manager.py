import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from restberus.common.models.base import APIId
from restberus.common.models.enums import RunStatus
from restberus.server.errors import HelmError
from restberus.server.run.run import Run
from restberus.server.telemetry.code_coverage.code_coverage_collector import (
    CoveragePreflightError,
)
from tests._fixtures.factories import default_deployment_config
from tests._fixtures.orchestration import build_run_manager
from tests._fixtures.settings import default_settings


@pytest.fixture
def run_obj():
    return Run(
        id="run-1",
        experiment_id="exp-1",
        tool_name="resttestgen",
        interaction_budget=1000,
        namespace="ns-1",
        repetition=1,
        api_id=APIId.from_str("train-ticket/service"),
        deployment_config=default_deployment_config(),
    )


@pytest.fixture
def run_manager(mock_deps, run_obj):
    # Capture is always on, so the tool targets the capture proxy port; the
    # endpoint mocks below expose it.
    return build_run_manager(
        mock_deps,
        default_settings(coverage_samples_per_minute=1),
        run_obj,
    )


async def test_cleanup_namespace(run_manager, mock_deps):
    await run_manager.cleanup_namespace()
    assert mock_deps["k8s"].delete_namespace.called


async def test_execute_run(run_manager, mock_deps):
    # Mock all steps
    mock_deps["k8s"].discover_service_endpoints.return_value = [
        MagicMock(service_name="service", port=9092, url="http://service:9092")
    ]
    mock_deps["api"].get_raw_oas.return_value = "{}"
    mock_deps["api"].get_raw_dictionary.return_value = {}
    mock_deps["tool"].run_tool.return_value = MagicMock(logs=None)

    # We need to mock periodic tasks to return immediately or be cancelled
    # Mock sleep(5) to return None, and subsequent sleeps to cancel
    async def mock_sleep(seconds):
        if seconds == 5:
            return
        raise asyncio.CancelledError()

    with patch("asyncio.sleep", side_effect=mock_sleep):
        try:
            await run_manager._execute_run()
        except asyncio.CancelledError:
            pass

    assert mock_deps["k8s"].create_namespace.called
    assert mock_deps["helm"].deploy_chart.called
    assert mock_deps["tool"].run_tool.called
    assert mock_deps["run_repo"].save_run.called


async def test_run_failure(run_manager, mock_deps):
    # Mock deployment failure
    mock_deps["helm"].deploy_chart.side_effect = Exception("Deploy failed")

    with patch("asyncio.sleep", return_value=None):
        await run_manager.run()

    assert run_manager._run.status == RunStatus.FAILED
    assert "Deploy failed" in run_manager._run.errors[0]


async def test_coverage_preflight_failure_fails_the_run_before_the_tool(run_manager, mock_deps):
    # A pod that cannot report coverage would contribute nothing but zeros for the whole
    # run, and the run would still look successful. Fail it up front instead.
    mock_deps["k8s"].discover_service_endpoints.return_value = [
        MagicMock(service_name="service", port=9092, url="http://service:9092")
    ]
    mock_deps["coverage"].preflight.side_effect = CoveragePreflightError(
        "1/1 coverage target(s) cannot report coverage: "
        "JaCoCo failed for 'flight-search': Unsupported class file major version 65"
    )

    with patch("asyncio.sleep", return_value=None):
        await run_manager.run()

    assert run_manager._run.status == RunStatus.FAILED
    assert "Unsupported class file major version 65" in run_manager._run.errors[0]
    mock_deps["tool"].run_tool.assert_not_called()


async def test_coverage_preflight_skipped_when_coverage_disabled(mock_deps, run_obj):
    manager = build_run_manager(
        mock_deps,
        default_settings(coverage_enabled=False, coverage_samples_per_minute=1),
        run_obj,
    )
    mock_deps["k8s"].discover_service_endpoints.return_value = [
        MagicMock(service_name="service", port=9092, url="http://service:9092")
    ]
    mock_deps["api"].get_raw_oas.return_value = "{}"
    mock_deps["api"].get_raw_dictionary.return_value = {}
    mock_deps["tool"].run_tool.return_value = MagicMock(logs=None)

    async def mock_sleep(seconds):
        if seconds == 5:
            return
        raise asyncio.CancelledError()

    with patch("asyncio.sleep", side_effect=mock_sleep):
        try:
            await manager._execute_run()
        except asyncio.CancelledError:
            pass

    mock_deps["coverage"].preflight.assert_not_called()


def _mock_happy_path(mock_deps):
    mock_deps["k8s"].discover_service_endpoints.return_value = [
        MagicMock(service_name="service", port=9092, url="http://service:9092")
    ]
    mock_deps["api"].get_raw_oas.return_value = "{}"
    mock_deps["api"].get_raw_dictionary.return_value = {}
    mock_deps["k8s"].get_restarted_app_containers.return_value = []
    mock_deps["telemetry_repo"].count_traffic_entries_for_run.return_value = 0
    mock_deps["traffic"].collect.return_value = ([], None, [])


async def _execute_with_cancelling_sleeps(manager):
    async def mock_sleep(seconds):
        if seconds == 5:
            return
        raise asyncio.CancelledError()

    with patch("asyncio.sleep", side_effect=mock_sleep):
        try:
            await manager._execute_run()
        except asyncio.CancelledError:
            pass


async def _run_with_cancelling_sleeps(manager):
    async def mock_sleep(seconds):
        if seconds == 5:
            return
        raise asyncio.CancelledError()

    with patch("asyncio.sleep", side_effect=mock_sleep):
        await manager.run()


async def test_pod_log_collection_runs_and_final_pull_wired(run_manager, mock_deps):
    _mock_happy_path(mock_deps)
    mock_deps["tool"].run_tool.return_value = MagicMock(logs=None)

    await _run_with_cancelling_sleeps(run_manager)

    # Collected during the run lifecycle (periodic loop and/or the final pull at stop).
    assert mock_deps["pod_logs"].collect.await_count >= 1
    # The tool run gets a callback to pull logs before its Job is deleted.
    assert mock_deps["tool"].run_tool.call_args.kwargs["final_log_pull"] is not None


async def test_pod_logs_disabled_skips_collection(mock_deps, run_obj):
    manager = build_run_manager(
        mock_deps,
        default_settings(pod_logs_enabled=False, coverage_samples_per_minute=1),
        run_obj,
    )
    _mock_happy_path(mock_deps)
    mock_deps["tool"].run_tool.return_value = MagicMock(logs=None)

    await _run_with_cancelling_sleeps(manager)

    mock_deps["pod_logs"].collect.assert_not_called()
    assert mock_deps["tool"].run_tool.call_args.kwargs["final_log_pull"] is None


async def test_pod_logs_collected_on_deploy_failure(mock_deps, run_obj):
    """A failed deployment must still leave SUT pod logs behind (final pull before cleanup)."""
    manager = build_run_manager(
        mock_deps,
        default_settings(coverage_samples_per_minute=1),
        run_obj,
    )
    mock_deps["helm"].deploy_chart.side_effect = HelmError("context deadline exceeded")

    with patch("asyncio.sleep", return_value=None):
        await manager.run()

    assert manager._run.status == RunStatus.FAILED
    assert "Run deployment timeout" in manager._run.errors[0]
    # The final pod-log pull ran even though deployment failed...
    assert mock_deps["pod_logs"].collect.await_count >= 1
    # ...and it happened before the namespace was cleaned up.
    assert mock_deps["k8s"].delete_namespace.called


async def test_helm_capacity_timeout_does_not_call_wait_until_ready(run_manager, mock_deps):
    mock_deps["helm"].deploy_chart.side_effect = HelmError("timed out waiting for the condition")

    with patch("asyncio.sleep", return_value=None):
        await run_manager.run()

    mock_deps["k8s"].wait_until_ready.assert_not_called()
    assert run_manager._run.status == RunStatus.FAILED
    assert "Run deployment timeout" in run_manager._run.errors[0]


async def test_helm_context_deadline_does_not_call_wait_until_ready(run_manager, mock_deps):
    mock_deps["helm"].deploy_chart.side_effect = HelmError("context deadline exceeded")

    with patch("asyncio.sleep", return_value=None):
        await run_manager.run()

    mock_deps["k8s"].wait_until_ready.assert_not_called()
    assert run_manager._run.status == RunStatus.FAILED
    assert "Run deployment timeout" in run_manager._run.errors[0]


async def test_non_timeout_helm_error_does_not_call_wait_until_ready(run_manager, mock_deps):
    mock_deps["helm"].deploy_chart.side_effect = HelmError(
        "helm upgrade --install failed (rc=1): values don't meet requirements"
    )

    with patch("asyncio.sleep", return_value=None):
        await run_manager.run()

    mock_deps["k8s"].wait_until_ready.assert_not_called()
    assert run_manager._run.status == RunStatus.FAILED


async def test_run_marks_failed_on_sut_restart(run_manager, mock_deps):
    # A clean run that nonetheless had a SUT container restart must be failed so it
    # is treated as invalid and retried (its coverage is unreliable).
    mock_deps["k8s"].get_restarted_app_containers.return_value = [("pod-1", "my-service", 2)]

    with patch.object(run_manager, "_execute_run", new=AsyncMock(return_value=None)):
        await run_manager.run()

    mock_deps["k8s"].get_restarted_app_containers.assert_called_once()
    assert run_manager._run.status == RunStatus.FAILED
    assert any(
        "restarted" in e and "coverage may be unreliable" in e for e in run_manager._run.errors
    )


async def test_run_completed_without_sut_restart(run_manager, mock_deps):
    mock_deps["k8s"].get_restarted_app_containers.return_value = []

    with patch.object(run_manager, "_execute_run", new=AsyncMock(return_value=None)):
        await run_manager.run()

    assert run_manager._run.status == RunStatus.COMPLETED


async def test_running_tool_status_is_persisted(run_manager, mock_deps):
    # The RUNNING_TOOL transition must be written to the DB, otherwise every
    # in-progress run reads as DEPLOYING and wedged runs can't be distinguished
    # from active ones.
    mock_deps["k8s"].discover_service_endpoints.return_value = [
        MagicMock(service_name="service", port=9092, url="http://service:9092")
    ]
    mock_deps["api"].get_raw_oas.return_value = "{}"
    mock_deps["api"].get_raw_dictionary.return_value = {}
    mock_deps["tool"].run_tool.return_value = MagicMock(logs=None)

    persisted_statuses: list[RunStatus] = []

    async def record_save(run):
        persisted_statuses.append(run.status)

    mock_deps["run_repo"].save_run.side_effect = record_save

    async def mock_sleep(seconds):
        if seconds == 5:
            return
        raise asyncio.CancelledError()

    with patch("asyncio.sleep", side_effect=mock_sleep):
        try:
            await run_manager._execute_run()
        except asyncio.CancelledError:
            pass

    assert RunStatus.RUNNING_TOOL in persisted_statuses
    assert run_manager._run.errors == []
