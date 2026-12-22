import pytest

from restberus.common.models.base import APIId
from restberus.common.models.enums import RunStatus
from tests._fixtures.factories import create_dummy_experiment, create_dummy_run


def _valid_start_payload(**overrides):
    payload = {
        "name": "Errors Exp",
        "tools": ["restler"],
        "api_ids": ["train-ticket/ts-basic-service"],
        "interaction_budget": 1000,
        "runs_per_combination": 1,
        "max_parallel_runs": 1,
        "seed": 7,
    }
    payload.update(overrides)
    return payload


@pytest.mark.parametrize(
    "payload_override",
    [
        ({"api_ids": ["bogus"]}),
        ({"api_ids": ["not-a-system/chart"]}),
        ({"tools": ["nope"]}),
    ],
)
async def test_start_experiment_validation_returns_4XX(
    client,
    mock_manager,
    payload_override,
):
    response = await client.post("/experiments", json=_valid_start_payload(**payload_override))

    assert 400 <= response.status_code < 500
    mock_manager.start_experiment.assert_not_called()


@pytest.mark.parametrize(
    "field, value",
    [
        ("interaction_budget", 5),  # below ge=1000
        ("max_parallel_runs", 99),  # above le=30
        ("runs_per_combination", 0),  # below ge=1
        ("seed", -1),  # below ge=0
    ],
)
async def test_start_experiment_out_of_bounds_returns_4XX(client, mock_manager, field, value):
    response = await client.post("/experiments", json=_valid_start_payload(**{field: value}))

    assert 400 <= response.status_code < 500
    mock_manager.start_experiment.assert_not_called()


@pytest.mark.parametrize(
    "delete_result, expected_status",
    [
        (False, 404),
        (True, 204),
    ],
)
async def test_delete_experiment(client, mock_manager, delete_result, expected_status):
    mock_manager.delete_experiment.return_value = delete_result

    response = await client.delete("/experiments/exp-1")

    assert response.status_code == expected_status
    mock_manager.delete_experiment.assert_awaited_once_with("exp-1")
    if expected_status == 404:
        assert response.json()["detail"] == "Experiment exp-1 not found"
    else:
        assert response.content == b""


async def test_merge_experiments_failure_returns_4XX(client, mock_manager):
    mock_manager.merge_experiments.return_value = False

    response = await client.post("/experiments/merge", json={"target_id": "t", "source_ids": ["s"]})

    assert 400 <= response.status_code < 500
    mock_manager.merge_experiments.assert_awaited_once_with("t", ["s"])


async def test_merge_experiments_value_error_returns_4XX(client, mock_manager):
    mock_manager.merge_experiments.side_effect = ValueError("bad")

    response = await client.post("/experiments/merge", json={"target_id": "t", "source_ids": ["s"]})

    assert 400 <= response.status_code < 500


def _experiment_with_run(run_id="r1"):
    """A real Experiment whose only run carries the asserted api_id."""
    exp = create_dummy_experiment(exp_id="exp-1")
    run = create_dummy_run(run_id=run_id, status=RunStatus.COMPLETED)
    run.api_id = APIId.from_str("train-ticket/ts-basic-service")
    exp.runs = [run]
    return exp


async def test_get_run_status_found_returns_200(client, mock_manager):
    mock_manager.resolve_experiment.return_value = _experiment_with_run("r1")

    response = await client.get("/experiments/exp-1/runs/r1")

    assert response.status_code == 200
    data = response.json()
    assert data["id"] == "r1"
    assert data["status"] == "completed"
    assert data["api_id"] == {"system": "train-ticket", "chart": "ts-basic-service"}


async def test_get_run_status_missing_run_returns_404(client, mock_manager):
    mock_manager.resolve_experiment.return_value = _experiment_with_run("r1")

    response = await client.get("/experiments/exp-1/runs/does-not-exist")

    assert response.status_code == 404
    assert response.json()["detail"] == "Run does-not-exist not found in experiment exp-1"
