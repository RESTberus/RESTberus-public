import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from kubernetes_asyncio import client as k8s_client

from restberus.server.errors import ToolRunError, ToolTimeoutError
from restberus.server.tools.job_waiter import JobWaiter
from tests.server.tools._helpers import _job_with_condition

TIMEOUT = 120


def _make_waiter(job=None, *, read_error=None):
    read_job = AsyncMock(return_value=job)
    if read_error is not None:
        read_job.side_effect = read_error
    return JobWaiter(read_job=read_job)


async def test_wait_deadline_exceeded_raises_timeout():
    waiter = _make_waiter(
        _job_with_condition("Failed", "True", reason="DeadlineExceeded", message="deadline")
    )
    final_pull = AsyncMock()

    with patch("asyncio.sleep", return_value=None):
        with pytest.raises(ToolTimeoutError):
            await waiter.wait("job-x", "ns", TIMEOUT, final_log_pull=final_pull)

    final_pull.assert_awaited_once()


async def test_wait_completed_pulls_final_logs():
    waiter = _make_waiter(_job_with_condition("Complete", "True"))
    final_pull = AsyncMock()

    with patch("asyncio.sleep", return_value=None):
        result = await waiter.wait("job-x", "ns", TIMEOUT, final_log_pull=final_pull)

    assert result is None
    final_pull.assert_awaited_once()


async def test_wait_completed_without_final_pull():
    waiter = _make_waiter(_job_with_condition("Complete", "True"))

    with patch("asyncio.sleep", return_value=None):
        assert await waiter.wait("job-x", "ns", TIMEOUT) is None


async def test_wait_404_raises_run_error():
    waiter = _make_waiter(read_error=k8s_client.ApiException(status=404))

    with patch("asyncio.sleep", return_value=None):
        with pytest.raises(ToolRunError) as exc_info:
            await waiter.wait("job-x", "ns", TIMEOUT)

    assert not isinstance(exc_info.value, ToolTimeoutError)
    assert "disappeared" in exc_info.value.message


async def test_wait_stop_event_pulls_final_logs():
    waiter = _make_waiter(_job_with_condition("Complete", "True"))
    final_pull = AsyncMock()
    stop_event = asyncio.Event()
    stop_event.set()

    with patch("asyncio.sleep", return_value=None):
        result = await waiter.wait(
            "job-x", "ns", TIMEOUT, stop_event=stop_event, final_log_pull=final_pull
        )

    assert result is None
    final_pull.assert_awaited_once()


async def test_wait_no_timeout_returns_on_stop_event():
    """With the wall-clock cap disabled (timeout=None), the stop_event still ends the wait."""
    waiter = _make_waiter(_job_with_condition("Complete", "True"))
    stop_event = asyncio.Event()
    stop_event.set()

    with patch("asyncio.sleep", return_value=None):
        assert await waiter.wait("job-x", "ns", None, stop_event=stop_event) is None


async def test_wait_backoff_limit_exceeded_raises_run_error():
    """BackoffLimitExceeded is a crash-loop failure, not a timeout — must raise ToolRunError."""
    waiter = _make_waiter(
        _job_with_condition("Failed", "True", reason="BackoffLimitExceeded", message="backoff")
    )
    final_pull = AsyncMock()

    with patch("asyncio.sleep", return_value=None):
        with pytest.raises(ToolRunError) as exc_info:
            await waiter.wait("job-x", "ns", TIMEOUT, final_log_pull=final_pull)

    assert not isinstance(exc_info.value, ToolTimeoutError)
    final_pull.assert_awaited_once()


async def test_wait_safety_timeout_pulls_final_logs():
    """The waiter-side timeout (job never terminal) still gives logs a last chance."""
    waiter = _make_waiter(_job_with_condition(None, None))
    final_pull = AsyncMock()

    with patch("asyncio.sleep", return_value=None), patch("time.monotonic", side_effect=[0, 999]):
        with pytest.raises(ToolTimeoutError):
            await waiter.wait("job-x", "ns", TIMEOUT, final_log_pull=final_pull)

    final_pull.assert_awaited_once()


async def test_wait_final_pull_failure_is_swallowed():
    """A failing final log pull must not mask the job outcome."""
    waiter = _make_waiter(_job_with_condition("Complete", "True"))
    final_pull = AsyncMock(side_effect=RuntimeError("pull failed"))

    with patch("asyncio.sleep", return_value=None):
        assert await waiter.wait("job-x", "ns", TIMEOUT, final_log_pull=final_pull) is None


async def test_wait_no_timeout_completes_without_safety_cap():
    """With timeout=None the safety cap never fires; a terminal job still returns normally."""
    waiter = _make_waiter(_job_with_condition("Complete", "True"))

    with patch("asyncio.sleep", return_value=None):
        assert await waiter.wait("job-x", "ns", None) is None
