from unittest.mock import AsyncMock

import pytest

from restberus.server.config import Settings
from restberus.server.tools import ToolManager


@pytest.fixture
def mock_core_api():
    return AsyncMock()


@pytest.fixture
def mock_batch_api():
    return AsyncMock()


@pytest.fixture
def settings(tmp_path):
    # Create a dummy tools directory
    tools_dir = tmp_path / "tools"
    tools_dir.mkdir()

    restler_dir = tools_dir / "restler"
    restler_dir.mkdir()
    (restler_dir / "config.json").write_text('{"image": "restler:latest"}')
    (restler_dir / "wrapper.sh").write_text("#!/bin/sh\necho hello")

    return Settings(tool_executables_path=tools_dir, database_url="sqlite:///:memory:")


@pytest.fixture
def tool_manager(settings, mock_core_api, mock_batch_api):
    return ToolManager(settings, mock_core_api, mock_batch_api)
