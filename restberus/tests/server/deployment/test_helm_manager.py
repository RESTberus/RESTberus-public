from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from restberus.server.deployment.helm_manager import HelmManager
from restberus.server.errors import HelmError
from tests._fixtures.settings import default_settings


@pytest.fixture
def helm_manager():
    return HelmManager(default_settings(helm_base_path=Path("/tmp/helm")))


async def test_deploy_chart_success(helm_manager):
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (b"deployed", b"")
    mock_proc.returncode = 0

    with patch("asyncio.create_subprocess_exec", return_value=mock_proc):
        result = await helm_manager.deploy_chart("sys", "svc", "ns")
        assert result.success
        assert "upgrade --install" in result.command


async def test_deploy_chart_fail(helm_manager):
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (b"", b"error")
    mock_proc.returncode = 1

    with patch("asyncio.create_subprocess_exec", return_value=mock_proc):
        with pytest.raises(HelmError):
            await helm_manager.deploy_chart("sys", "svc", "ns")


async def test_list_charts(helm_manager):
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (b"chart1\nchart2\n", b"")
    mock_proc.returncode = 0

    with patch("asyncio.create_subprocess_exec", return_value=mock_proc):
        charts = await helm_manager.list_charts("ns")
        assert charts == ["chart1", "chart2"]
