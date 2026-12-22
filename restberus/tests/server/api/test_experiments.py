from unittest.mock import MagicMock

import pytest

from restberus.common.models.enums import ReportStatus
from restberus.common.models.experiment_report import ExperimentReport
from restberus.server.experiment.experiment import Experiment, ExperimentStatus
from restberus.server.persistence.experiment_run_repository import ExperimentListing
from tests._fixtures.factories import create_dummy_experiment, create_dummy_run


def _mock_experiment(**fields):
    """A `MagicMock(spec=Experiment)` with the given attributes set."""
    exp = MagicMock(spec=Experiment)
    for key, value in fields.items():
        setattr(exp, key, value)
    return exp


async def test_list_experiments(client, mock_manager):
    mock_exp = _mock_experiment(
        id="exp-1",
        name="Test",
        status=ExperimentStatus.COMPLETED,
        started_at=1000,
    )
    mock_manager.list_all_experiments.return_value = [
        ExperimentListing(experiment=mock_exp, run_count=3, completed_count=2)
    ]

    response = await client.get("/experiments")

    assert response.status_code == 200
    data = response.json()
    assert len(data["experiments"]) == 1
    assert data["experiments"][0]["id"] == "exp-1"
    assert data["experiments"][0]["run_count"] == 3
    assert data["experiments"][0]["completed_count"] == 2


async def test_get_experiment_status(client, mock_manager):
    mock_manager.resolve_experiment.return_value = create_dummy_experiment(
        exp_id="exp-1", name="Test"
    )

    response = await client.get("/experiments/exp-1")
    assert response.status_code == 200
    assert response.json()["id"] == "exp-1"


async def test_cancel_experiment_api(client, mock_manager):
    mock_manager.resolve_experiment.return_value = MagicMock()

    response = await client.post("/experiments/exp-1/cancel")
    assert response.status_code == 204
    mock_manager.cancel_experiment.assert_awaited_once()


async def test_request_experiment_report_api(client, mock_manager):
    mock_manager.resolve_experiment.return_value = _mock_experiment(id="exp-1")
    mock_manager.request_experiment_report.return_value = ReportStatus.GENERATING

    response = await client.post("/experiments/exp-1/report")
    assert response.status_code == 202
    data = response.json()
    assert data["experiment_id"] == "exp-1"
    assert data["status"] == "generating"
    assert data["report"] is None


def _completed_report():
    return ExperimentReport(
        id="exp-1",
        name="Test",
        status=ExperimentStatus.COMPLETED,
        total_runs=0,
        total_valid_runs=0,
        runs=[],
    )


@pytest.mark.parametrize(
    "stored_report, expected_status, expected_body_status, expect_report",
    [
        # completed: report assembled and returned
        ((ReportStatus.COMPLETED, None, _completed_report()), 200, "completed", True),
        # still generating: 200 with no report payload yet
        ((ReportStatus.GENERATING, None, None), 200, "generating", False),
        # never requested: 404
        (None, 404, None, False),
    ],
)
async def test_get_experiment_report(
    client, mock_manager, stored_report, expected_status, expected_body_status, expect_report
):
    mock_manager.resolve_experiment.return_value = _mock_experiment(id="exp-1")
    mock_manager.get_stored_report.return_value = stored_report

    response = await client.get("/experiments/exp-1/report?normalize_auc_values=false")

    assert response.status_code == expected_status
    if expected_status != 200:
        return
    data = response.json()
    assert data["status"] == expected_body_status
    if expect_report:
        assert data["report"]["id"] == "exp-1"
    else:
        assert data["report"] is None


async def test_start_experiment(client, mock_manager):
    mock_manager.start_experiment.return_value = create_dummy_experiment(
        exp_id="new-exp", name="New Exp"
    )

    payload = {
        "name": "New Exp",
        "tools": ["restler"],
        "api_ids": ["train-ticket/ts-basic-service"],
        "interaction_budget": 1000,
        "runs_per_combination": 1,
        "max_parallel_runs": 1,
    }

    response = await client.post("/experiments", json=payload)

    assert response.status_code == 202
    assert response.json()["id"] == "new-exp"


async def test_cleanup_experiment_api(client, mock_manager):
    mock_manager.resolve_experiment.return_value = _mock_experiment(id="exp-1")
    mock_manager.cleanup_experiment.return_value = [create_dummy_run("run-1", "exp-1")]

    response = await client.post("/experiments/exp-1/cleanup")

    assert response.status_code == 200
    mock_manager.cleanup_experiment.assert_awaited_once_with("exp-1", dry_run=False)
    data = response.json()
    assert data["experiment_id"] == "exp-1"
    assert data["dry_run"] is False
    assert data["deleted_runs"] == 1
    assert data["deleted_run_ids"] == ["run-1"]


async def test_cleanup_experiment_api_dry_run(client, mock_manager):
    mock_manager.resolve_experiment.return_value = _mock_experiment(id="exp-1")
    mock_manager.cleanup_experiment.return_value = [create_dummy_run("run-1", "exp-1")]

    response = await client.post("/experiments/exp-1/cleanup?dry_run=true")

    assert response.status_code == 200
    mock_manager.cleanup_experiment.assert_awaited_once_with("exp-1", dry_run=True)
    data = response.json()
    assert data["experiment_id"] == "exp-1"
    assert data["dry_run"] is True
    assert data["deleted_runs"] == 1
    assert data["deleted_run_ids"] == ["run-1"]


async def test_cleanup_experiment_api_not_found(client, mock_manager):
    mock_manager.resolve_experiment.return_value = None

    response = await client.post("/experiments/missing/cleanup")

    assert response.status_code == 404


async def test_cleanup_experiment_api_running(client, mock_manager):
    mock_manager.resolve_experiment.return_value = _mock_experiment(id="exp-1")
    mock_manager.cleanup_experiment.side_effect = ValueError("Cannot clean up a running experiment")

    response = await client.post("/experiments/exp-1/cleanup")

    assert response.status_code == 400


async def test_retry_experiment_api(client, mock_manager):
    mock_manager.resolve_experiment.return_value = _mock_experiment(id="exp-1")
    mock_manager.retry_experiment.return_value = _mock_experiment(
        id="exp-1",
        name="Test",
        status=ExperimentStatus.RUNNING,
        started_at=1000,
        ended_at=None,
        runs=[],
        errors=[],
    )

    response = await client.post("/experiments/exp-1/retry")

    assert response.status_code == 202
    assert response.json()["id"] == "exp-1"


async def test_retry_experiment_api_not_found(client, mock_manager):
    mock_manager.resolve_experiment.return_value = None

    response = await client.post("/experiments/missing/retry")

    assert response.status_code == 404


async def test_retry_experiment_api_running(client, mock_manager):
    mock_manager.resolve_experiment.return_value = _mock_experiment(id="exp-1")
    mock_manager.retry_experiment.side_effect = ValueError("Cannot retry a running experiment")

    response = await client.post("/experiments/exp-1/retry")

    assert response.status_code == 400
