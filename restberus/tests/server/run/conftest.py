import pytest

from tests._fixtures.orchestration import build_orchestration_deps_async_helm


@pytest.fixture
def mock_deps():
    # RunManager awaits helm, so this subtree uses the async-helm variant.
    return build_orchestration_deps_async_helm()
