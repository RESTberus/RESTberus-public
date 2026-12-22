import pytest

from tests._fixtures.orchestration import build_orchestration_deps_sync_helm


@pytest.fixture
def mock_deps():
    return build_orchestration_deps_sync_helm()
