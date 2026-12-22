import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from restberus.common.models.enums import ExperimentStatus, RunStatus
from restberus.server.persistence.experiment_run_repository import ExperimentListing
from tests._fixtures.factories import (
    create_dummy_experiment,
    create_dummy_run,
    default_deployment_config,
    default_experiment_config,
)
from tests._fixtures.orchestration import build_executor
from tests._fixtures.settings import default_settings


@pytest.fixture
def executor(mock_deps):
    return build_executor(mock_deps, default_settings())


async def test_resolve_experiment(executor):
    exp_id = "exp-1"
    mock_exp = create_dummy_experiment(exp_id=exp_id, name="Test")

    mock_active = MagicMock()
    mock_active.experiment = mock_exp
    executor._active_experiments[exp_id] = mock_active

    # Mock repo to return None for both ID and Name to ensure we hit active experiments
    executor.experiment_run_repo.get_experiment.return_value = None
    executor.experiment_run_repo.get_experiment_by_name.return_value = None

    resolved = await executor.resolve_experiment(exp_id)
    assert resolved == mock_exp

    # Name match
    resolved_by_name = await executor.resolve_experiment("Test")
    assert resolved_by_name == mock_exp


async def test_cancel_experiment(executor):
    exp_id = "exp-1"
    mock_active = MagicMock()
    mock_active.experiment.id = exp_id

    # task must be awaitable and cancellable
    task = asyncio.create_task(asyncio.sleep(0))
    await task
    mock_active.task = task

    mock_active.run_tasks = []
    executor._active_experiments[exp_id] = mock_active

    await executor.cancel_experiment(exp_id)

    assert exp_id not in executor._active_experiments


async def test_list_all_experiments(executor):
    # Active experiment
    config = default_experiment_config()
    executor.helm_manager.get_deployment_config.return_value = default_deployment_config()
    await executor.start_experiment(config, "Active")

    # Mock repository to return one completed experiment (with its run counts).
    completed_exp = MagicMock()
    completed_exp.id = "completed-1"
    executor.experiment_run_repo.list_experiments.return_value = [
        ExperimentListing(experiment=completed_exp, run_count=2, completed_count=1)
    ]

    all_exps = await executor.list_all_experiments()
    assert any(
        listing.experiment.id == "completed-1" and listing.run_count == 2 for listing in all_exps
    )


async def test_shutdown(executor):
    # Start an experiment
    config = default_experiment_config()
    executor.helm_manager.get_deployment_config.return_value = default_deployment_config()
    await executor.start_experiment(config, "ToShutDown")

    exp_id = list(executor._active_experiments.keys())[0]

    with patch.object(executor, "cancel_experiment", AsyncMock()) as mock_cancel:
        await executor.shutdown()
        assert mock_cancel.called
        assert mock_cancel.call_args[0][0] == exp_id


async def test_cleanup_experiment_deletes_under_budget(executor):
    exp = create_dummy_experiment()
    # Only COMPLETED runs are validated; give them an end time so the budget check runs.
    under = create_dummy_run("run-under", exp.id, status=RunStatus.COMPLETED)
    over = create_dummy_run("run-over", exp.id, status=RunStatus.COMPLETED)
    under.ended_at = under.started_at + 60
    over.ended_at = over.started_at + 60
    exp.runs = [under, over]
    executor.experiment_run_repo.get_experiment.return_value = exp
    # under: below budget -> deleted; over: at budget -> kept.
    executor.telemetry_repo.count_traffic_for_runs.return_value = {
        "run-under": (10, 60.0),
        "run-over": (under.interaction_budget, 60.0),
    }

    deleted = await executor.cleanup_experiment(exp.id)

    assert [run.id for run in deleted] == ["run-under"]
    executor.experiment_run_repo.delete_runs.assert_awaited_once_with(["run-under"])
    executor.report_repo.delete_reports_for_experiments.assert_awaited_once_with([exp.id])


async def test_cleanup_experiment_dry_run_deletes_nothing(executor):
    exp = create_dummy_experiment()
    under = create_dummy_run("run-under", exp.id, status=RunStatus.COMPLETED)
    over = create_dummy_run("run-over", exp.id, status=RunStatus.COMPLETED)
    under.ended_at = under.started_at + 60
    over.ended_at = over.started_at + 60
    exp.runs = [under, over]
    executor.experiment_run_repo.get_experiment.return_value = exp
    executor.telemetry_repo.count_traffic_for_runs.return_value = {
        "run-under": (10, 60.0),
        "run-over": (under.interaction_budget, 60.0),
    }

    deleted = await executor.cleanup_experiment(exp.id, dry_run=True)

    assert [run.id for run in deleted] == ["run-under"]
    executor.experiment_run_repo.delete_runs.assert_not_awaited()
    executor.report_repo.delete_reports_for_experiments.assert_not_awaited()


async def test_cleanup_experiment_running_raises(executor):
    executor._active_experiments["exp-1"] = MagicMock()
    with pytest.raises(ValueError):
        await executor.cleanup_experiment("exp-1")


async def test_cleanup_experiment_not_found(executor):
    executor.experiment_run_repo.get_experiment.return_value = None
    assert await executor.cleanup_experiment("missing") is None


async def test_retry_experiment_recreates_missing_combination(executor):
    executor.helm_manager.get_deployment_config.return_value = default_deployment_config()

    exp = create_dummy_experiment()
    exp.config = default_experiment_config(runs_per_combination=2)
    # Only repetition 1 survives (valid); repetition 2 has no run (e.g. removed by cleanup).
    valid = create_dummy_run("run-valid", exp.id)
    valid.repetition = 1
    exp.runs = [valid]
    executor.experiment_run_repo.get_experiment.return_value = exp
    executor.telemetry_repo.count_traffic_entries_for_run.return_value = valid.interaction_budget

    with patch.object(executor, "_execute_experiment", AsyncMock()) as mock_exec:
        result = await executor.retry_experiment(exp.id)
        await asyncio.sleep(0)

    assert result is exp
    assert exp.status == ExperimentStatus.RUNNING
    assert exp.id in executor._active_experiments
    # The valid run is not re-run; nothing was deleted.
    executor.experiment_run_repo.delete_runs.assert_awaited_once_with([])
    missing = mock_exec.call_args.kwargs["runs_to_execute"]
    assert [run.repetition for run in missing] == [2]
    assert missing[0] in exp.runs
    executor.report_repo.delete_reports_for_experiments.assert_awaited_once_with([exp.id])


async def test_retry_experiment_recreates_under_budget_run(executor):
    executor.helm_manager.get_deployment_config.return_value = default_deployment_config()

    exp = create_dummy_experiment()  # runs_per_combination=1
    under = create_dummy_run("run-under", exp.id, status=RunStatus.COMPLETED)
    under.repetition = 1
    under.ended_at = under.started_at + 60
    exp.runs = [under]
    executor.experiment_run_repo.get_experiment.return_value = exp
    executor.telemetry_repo.count_traffic_for_runs.return_value = {"run-under": (5, 60.0)}

    with patch.object(executor, "_execute_experiment", AsyncMock()) as mock_exec:
        result = await executor.retry_experiment(exp.id)
        await asyncio.sleep(0)

    assert result is exp
    executor.experiment_run_repo.delete_runs.assert_awaited_once_with(["run-under"])
    missing = mock_exec.call_args.kwargs["runs_to_execute"]
    assert len(missing) == 1
    assert missing[0].repetition == 1
    assert missing[0].id != "run-under"  # a fresh run, not the deleted one
    assert exp.runs == missing  # remaining (empty) + missing


async def test_retry_experiment_noop_when_complete(executor):
    executor.helm_manager.get_deployment_config.return_value = default_deployment_config()

    exp = create_dummy_experiment()  # runs_per_combination=1
    valid = create_dummy_run("run-valid", exp.id)
    valid.repetition = 1
    exp.runs = [valid]
    executor.experiment_run_repo.get_experiment.return_value = exp
    executor.telemetry_repo.count_traffic_entries_for_run.return_value = valid.interaction_budget

    with patch.object(executor, "_execute_experiment", AsyncMock()) as mock_exec:
        result = await executor.retry_experiment(exp.id)

    assert result is exp
    mock_exec.assert_not_called()
    assert exp.id not in executor._active_experiments
    executor.report_repo.delete_reports_for_experiments.assert_not_awaited()


async def test_retry_experiment_running_raises(executor):
    executor._active_experiments["exp-1"] = MagicMock()
    with pytest.raises(ValueError):
        await executor.retry_experiment("exp-1")


async def test_retry_experiment_not_found(executor):
    executor.experiment_run_repo.get_experiment.return_value = None
    assert await executor.retry_experiment("missing") is None
