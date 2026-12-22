import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from restberus.server.errors import ToolRunError
from restberus.server.tools import ToolManager
from restberus.server.tools.tool import ToolRunRequest
from tests._fixtures.settings import default_settings


@pytest.fixture
def tool_manager(tmp_path):
    tool_dir = tmp_path / "restler"
    tool_dir.mkdir()
    (tool_dir / "config.json").write_text(json.dumps({"image": "restler:latest"}), encoding="utf-8")
    (tool_dir / "wrapper.sh").write_text("#!/bin/sh\necho hi", encoding="utf-8")
    core_api = AsyncMock()
    batch_api = AsyncMock()
    return ToolManager(
        default_settings(tool_executables_path=tmp_path),
        core_api,
        batch_api,
    )


async def test_run_tool_stops_on_budget_signal(tool_manager):
    """When the stop_event is set, the job stops early after a final log pull."""
    request = ToolRunRequest(
        tool="restler",
        target_url="http://svc",
        namespace="ns",
        oas_content="{}",
        dictionary_content="{}",
        interaction_budget=10,
        timeout_seconds=60,
        enable_tracing=False,
    )

    # Job is still running; the stop signal (not a completion/timeout) ends the wait.
    mock_job = MagicMock()
    mock_job.status.conditions = []
    tool_manager._batch.read_namespaced_job.return_value = mock_job
    final_pull = AsyncMock()

    stop_event = asyncio.Event()
    stop_event.set()

    with patch("asyncio.sleep", return_value=None):
        result = await tool_manager.run_tool(
            request, stop_event=stop_event, final_log_pull=final_pull
        )

    assert result is None
    # The logs get a last chance to be pulled before the job is cleaned up (deleted).
    final_pull.assert_awaited_once()
    assert tool_manager._batch.delete_namespaced_job.called


async def test_run_tool_raises_on_job_failure(tool_manager):
    """ToolRunError from the waiter must propagate so the run is marked FAILED, not COMPLETED."""
    request = ToolRunRequest(
        tool="restler",
        target_url="http://svc",
        namespace="ns",
        oas_content="{}",
        interaction_budget=10,
        timeout_seconds=60,
        enable_tracing=False,
    )

    tool_manager._waiter.wait = AsyncMock(
        side_effect=ToolRunError("job crashed", details={"logs": "crash logs"})
    )

    with pytest.raises(ToolRunError):
        await tool_manager.run_tool(request, stop_event=asyncio.Event())

    # Cleanup still runs even on failure.
    assert tool_manager._batch.delete_namespaced_job.called
