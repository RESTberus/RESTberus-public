import pytest

from tests._fixtures.orchestration import build_reporter
from tests._fixtures.settings import default_settings

# `mock_deps` (sync-helm) is inherited from tests/server/experiment/conftest.py.


@pytest.fixture
def reporter(mock_deps):
    settings = default_settings(
        coverage_enabled=True,
        coverage_samples_per_minute=1,
    )
    return build_reporter(mock_deps, settings)
