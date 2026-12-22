from unittest.mock import AsyncMock

import pytest

from restberus.common.models.base import APIId
from restberus.server.api.models.experiments import StartExperimentRequest
from restberus.server.deployment.deployment_config import ApiConfig
from restberus.server.experiment.experiment import ExperimentConfig
from tests._fixtures.factories import default_deployment_config
from tests._fixtures.orchestration import build_executor
from tests._fixtures.settings import default_settings


def test_system_name_validation():
    # Valid
    config = ExperimentConfig(
        tools=["restler"],
        api_ids=[APIId.from_str("train-ticket/ts-basic-service")],
        interaction_budget=1000,
    )
    assert str(config.api_ids[0]) == "train-ticket/ts-basic-service"

    # Wildcard valid
    config = ExperimentConfig(
        tools=["restler"],
        api_ids=[APIId.from_str("train-ticket/*")],
        interaction_budget=1000,
    )
    assert str(config.api_ids[0]) == "train-ticket/*"

    # Invalid format (system membership is validated at the API layer against the
    # ServiceRegistry, not here; from_str only guards the system/chart shape).
    with pytest.raises(ValueError):
        APIId.from_str("invalid_system/service")


def test_api_request_validation():
    # Valid
    req = StartExperimentRequest(
        name="test",
        tools=["restler"],
        api_ids=["train-ticket/*"],
        interaction_budget=1000,
        runs_per_combination=1,
        max_parallel_runs=1,
    )
    assert req.api_ids[0] == "train-ticket/*"

    # Normalization
    req = StartExperimentRequest(
        name="test",
        tools=[" Restler "],
        api_ids=[" Train-Ticket/* "],
        interaction_budget=1000,
        runs_per_combination=1,
        max_parallel_runs=1,
    )
    assert req.tools == ["restler"]
    assert req.api_ids == ["train-ticket/*"]


@pytest.fixture
def executor(mock_deps):
    return build_executor(mock_deps, default_settings())


@pytest.mark.integration
async def test_wildcard_expansion(executor, mock_deps):
    # Setup mock services in helm_manager
    mock_deps["helm"].list_available_charts.return_value = [
        APIId.from_str("train-ticket/ts-basic-service"),
        APIId.from_str("train-ticket/ts-travel-service"),
    ]

    mock_deps["helm"].get_deployment_config.return_value = default_deployment_config(
        api=ApiConfig(service_name="any", port=80, base_path="/"),
        auth=None,
    )

    config = ExperimentConfig(
        tools=["restler"],
        api_ids=[APIId.from_str("train-ticket/*")],
        interaction_budget=1000,
    )

    # We don't want to actually run the experiment background task
    executor._execute_experiment = AsyncMock()

    experiment = await executor.start_experiment(config, "Wildcard Test")

    assert len(experiment.runs) == 2
    api_ids = {f"{run.api_id.system}/{run.api_id.chart}" for run in experiment.runs}
    assert "train-ticket/ts-basic-service" in api_ids
    assert "train-ticket/ts-travel-service" in api_ids
