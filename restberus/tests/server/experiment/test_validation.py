from unittest.mock import AsyncMock

from restberus.common.models.enums import RunStatus
from restberus.server.experiment.validation import check_runs_validity, validate_run
from tests._fixtures.factories import create_dummy_run


def _completed_run(run_id: str):
    run = create_dummy_run(run_id, status=RunStatus.COMPLETED)
    run.ended_at = run.started_at + 60
    return run


def test_validate_run_under_budget_is_invalid():
    assert validate_run(50, 100) is False


def test_validate_run_at_budget_is_valid():
    assert validate_run(100, 100) is True


async def test_check_runs_validity_failed_is_invalid():
    repo = AsyncMock()
    run = create_dummy_run("run-f", status=RunStatus.FAILED)

    validity = await check_runs_validity([run], repo)

    assert validity == {"run-f": False}
    repo.count_traffic_for_runs.assert_not_awaited()


async def test_check_runs_validity_with_enough_interactions_is_valid():
    repo = AsyncMock()
    run = _completed_run("run-ok")
    repo.count_traffic_for_runs.return_value = {"run-ok": (1000, 60.0)}

    validity = await check_runs_validity([run], repo)

    assert validity["run-ok"] is True
    repo.count_traffic_for_runs.assert_awaited_once_with(["run-ok"])


async def test_check_runs_validity_under_budget_is_invalid():
    repo = AsyncMock()
    run = _completed_run("run-low")
    repo.count_traffic_for_runs.return_value = {"run-low": (5, 60.0)}

    validity = await check_runs_validity([run], repo)

    assert validity["run-low"] is False


async def test_check_runs_validity_batches_multiple_runs():
    repo = AsyncMock()
    ok = _completed_run("run-ok")
    low = _completed_run("run-low")
    failed = create_dummy_run("run-failed", status=RunStatus.FAILED)
    pending = create_dummy_run("run-pending")
    repo.count_traffic_for_runs.return_value = {"run-ok": (1000, 60.0), "run-low": (5, 60.0)}

    validity = await check_runs_validity([ok, low, failed, pending], repo)

    assert validity == {
        "run-ok": True,
        "run-low": False,
        "run-failed": False,
        "run-pending": True,
    }
    repo.count_traffic_for_runs.assert_awaited_once_with(["run-ok", "run-low"])
