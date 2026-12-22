"""Poll a Kubernetes Job until it reaches a terminal state."""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from kubernetes_asyncio import client as k8s_client

from restberus.server.errors import ToolRunError, ToolTimeoutError
from restberus.server.tools.constants import (
    JOB_DEADLINE_EXCEEDED_REASON,
    JOB_POLL_INTERVAL_SECONDS,
)
from restberus.server.tools.models import JobOutcome, JobState

logger = logging.getLogger(__name__)

__all__ = ["FinalLogPull", "JobWaiter"]

#: (job_name, namespace) -> the Job, raising the raw ApiException on read failure.
ReadJob = Callable[[str, str], Awaitable[k8s_client.V1Job]]
#: Zero-arg callback pulling pod logs one last time before the Job is deleted.
FinalLogPull = Callable[[], Awaitable[None]]


class JobWaiter:
    """Poll a Job to completion."""

    def __init__(self, read_job: ReadJob) -> None:
        self._read_job = read_job

    @staticmethod
    def _classify(job: k8s_client.V1Job) -> JobOutcome:
        """Map a Job status to JobOutcome."""
        for condition in job.status.conditions or []:
            if condition.type == "Complete" and condition.status == "True":
                return JobOutcome(JobState.COMPLETE)
            if condition.type == "Failed" and condition.status == "True":
                return JobOutcome(JobState.FAILED, condition.reason, condition.message)
        return JobOutcome(JobState.RUNNING)

    async def wait(
        self,
        job_name: str,
        namespace: str,
        timeout: int | None,
        stop_event: asyncio.Event | None = None,
        final_log_pull: FinalLogPull | None = None,
    ) -> None:
        """Poll until the Job reaches a terminal state.

        Args:
            job_name: The name of the Job to monitor.
            namespace: The Kubernetes namespace of the Job.
            timeout: Maximum time in seconds to wait for a terminal state before raising a ToolTimeoutError.
            stop_event: Optional asyncio.Event that, when set, will stop waiting.
            final_log_pull: Optional callback awaited on every exit path, giving the
                caller a last chance to pull the tool pod's logs before the Job
                (and its pods) are deleted.

        Raises:
            ToolTimeoutError: If the Job hit its k8s deadline
            ToolRunError: If the Job failed for any non-timeout reasons, or its status could not be read.
        """
        start = time.monotonic()
        while True:
            elapsed = time.monotonic() - start
            if timeout is not None:
                if elapsed > timeout:
                    break

            if stop_event is not None and stop_event.is_set():
                logger.debug(
                    "Stop signal received (interaction budget reached), took %ds",
                    elapsed,
                )
                return await self._final_pull(final_log_pull)

            await asyncio.sleep(JOB_POLL_INTERVAL_SECONDS)

            job = await self._read_job_or_raise(job_name, namespace)
            outcome = self._classify(job)
            if outcome.state is JobState.RUNNING:
                logger.debug(
                    "Still running (%ds elapsed)",
                    elapsed,
                )
                continue

            return await self._handle_terminal(
                outcome, job_name, namespace, elapsed, final_log_pull
            )

        await self._raise_timeout(job_name, namespace, timeout, final_log_pull)

    @staticmethod
    async def _final_pull(final_log_pull: FinalLogPull | None) -> None:
        """Best-effort final log pull; must never mask the Job outcome."""
        if final_log_pull is None:
            return
        try:
            await final_log_pull()
        except Exception as exc:
            logger.warning("Final tool log pull failed: %s", exc)

    async def _read_job_or_raise(self, job_name: str, namespace: str) -> k8s_client.V1Job:
        try:
            return await self._read_job(job_name, namespace)
        except k8s_client.ApiException as exc:
            if exc.status == 404:
                raise ToolRunError(
                    f"Job {job_name!r} disappeared (possibly due to TTL cleanup)",
                    details={"job_name": job_name, "namespace": namespace},
                )
            raise ToolRunError(
                f"Failed to read job status for {job_name!r}: {exc}",
                details={"job_name": job_name, "namespace": namespace},
            ) from exc

    async def _handle_terminal(
        self,
        outcome: JobOutcome,
        job_name: str,
        namespace: str,
        elapsed: int | float,
        final_log_pull: FinalLogPull | None,
    ) -> None:
        await self._final_pull(final_log_pull)
        if outcome.state is JobState.COMPLETE:
            logger.debug("Completed (%ds)", elapsed)
            return

        details = {
            "job_name": job_name,
            "namespace": namespace,
            "elapsed_seconds": elapsed,
            "reason": outcome.reason,
            "message": outcome.message,
        }

        if outcome.reason == JOB_DEADLINE_EXCEEDED_REASON:
            logger.info(
                "Hit k8s deadline after %ds: %s",
                elapsed,
                outcome.message,
            )
            raise ToolTimeoutError(
                f"Tool job {job_name!r} exceeded its deadline",
                details=details,
            )

        logger.warning(
            "Failed (%ds). Reason: %s, Message: %s",
            elapsed,
            outcome.reason,
            outcome.message,
        )
        raise ToolRunError(
            f"Tool job {job_name!r} failed: {outcome.reason} - {outcome.message}",
            details=details,
        )

    async def _raise_timeout(
        self,
        job_name: str,
        namespace: str,
        timeout: int | float,
        final_log_pull: FinalLogPull | None,
    ) -> None:
        await self._final_pull(final_log_pull)
        raise ToolTimeoutError(
            f"Tool job {job_name!r} did not reach a terminal state within {timeout}s",
            details={
                "job_name": job_name,
                "namespace": namespace,
                "timeout": timeout,
            },
        )
