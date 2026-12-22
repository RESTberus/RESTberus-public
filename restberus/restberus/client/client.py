"""Async client wrapping the restberus Experiment API."""

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any, Type, TypeVar

import httpx
from pydantic import BaseModel

from restberus.client.errors import ConnectionError, ServerError
from restberus.common.models.dto.responses import (
    CleanupResponse,
    ExperimentListResponse,
    ExperimentReportResponse,
    ExperimentStatusResponse,
    RunStatusResponse,
)
from restberus.common.models.enums import ExperimentStatus, ReportStatus
from restberus.common.models.experiment_report import ExperimentReport

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class RestberusClient:
    """Async client wrapping the restberus REST API."""

    def __init__(self, base_url: str, *, timeout: float = 900.0):
        limits = httpx.Limits(
            max_keepalive_connections=5, max_connections=10, keepalive_expiry=30.0
        )
        self._client = httpx.AsyncClient(base_url=base_url, timeout=timeout, limits=limits)

    async def __aenter__(self) -> "RestberusClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._client.aclose()

    async def _request(
        self,
        method: str,
        path: str,
        response_model: Type[T] | None = None,
        body: dict | None = None,
        params: dict | None = None,
    ) -> Any:
        """Internal helper for making typed HTTP requests."""
        try:
            resp = await self._client.request(method, path, json=body, params=params)
        except httpx.RequestError as exc:
            raise ConnectionError(f"Network error: {exc}") from exc

        if resp.is_error:
            try:
                error_data = resp.json()
                # restberus errors use {message, error_code}; FastAPI HTTPException uses {detail}.
                message = str(error_data.get("message") or error_data.get("detail") or resp.text)
                error_code = error_data.get("error_code")
            except Exception:
                message = resp.text
                error_code = "UNKNOWN_ERROR"

            raise ServerError(
                f"Server error: {message}",
                status_code=resp.status_code,
                error_code=error_code,
            )

        if resp.status_code == 204:  # No content
            return None

        if response_model:
            return response_model.model_validate(resp.json())

        try:
            return resp.json()
        except Exception:
            return None

    async def healthz(self) -> dict:
        """Check liveness."""
        return await self._request("GET", "/healthz")

    async def start_experiment(
        self,
        name: str,
        tools: list[str],
        api_servers: list[str],
        interaction_budget: int = 10000,
        runs_per_combination: int = 1,
        max_parallel_runs: int = 2,
        seed: int | None = None,
        set_tool_execution_seed: bool = True,
    ) -> ExperimentStatusResponse:
        """Start a new experiment. Returns the experiment status (202)."""
        payload = {
            "name": name,
            "tools": tools,
            "api_ids": api_servers,
            "interaction_budget": interaction_budget,
            "runs_per_combination": runs_per_combination,
            "max_parallel_runs": max_parallel_runs,
            "set_tool_execution_seed": set_tool_execution_seed,
        }

        if seed is not None:
            payload["seed"] = seed

        return await self._request(
            "POST", "/experiments", response_model=ExperimentStatusResponse, body=payload
        )

    async def get_experiment_status(self, experiment_id: str) -> ExperimentStatusResponse:
        """Get the full status of an experiment (by ID or name)."""
        return await self._request(
            "GET", f"/experiments/{experiment_id}", response_model=ExperimentStatusResponse
        )

    async def list_experiments(self) -> ExperimentListResponse:
        """List all experiments."""
        return await self._request("GET", "/experiments", response_model=ExperimentListResponse)

    async def cancel_experiment(self, experiment_id: str) -> None:
        """Cancel a running experiment (by ID or name)."""
        await self._request("POST", f"/experiments/{experiment_id}/cancel")

    async def delete_experiment(self, experiment_id: str) -> None:
        """Delete an experiment and its data entirely."""
        await self._request("DELETE", f"/experiments/{experiment_id}")

    async def merge_experiments(self, target_id: str, source_ids: list[str]) -> None:
        """Merge multiple source experiments into a target."""
        payload = {"target_id": target_id, "source_ids": source_ids}
        await self._request("POST", "/experiments/merge", body=payload)

    async def cleanup_experiment(self, experiment_id: str, dry_run: bool = False) -> CleanupResponse:
        """Delete an experiment's under-budget runs (by ID or name).

        With ``dry_run`` no runs are deleted; the response previews what would be removed.
        """
        return await self._request(
            "POST",
            f"/experiments/{experiment_id}/cleanup",
            response_model=CleanupResponse,
            params={"dry_run": dry_run},
        )

    async def retry_experiment(self, experiment_id: str) -> ExperimentStatusResponse:
        """Re-run an experiment's under-budget runs (by ID or name)."""
        return await self._request(
            "POST",
            f"/experiments/{experiment_id}/retry",
            response_model=ExperimentStatusResponse,
        )

    async def get_run_status(self, experiment_id: str, run_id: str) -> RunStatusResponse:
        """Get status of an individual run."""
        return await self._request(
            "GET",
            f"/experiments/{experiment_id}/runs/{run_id}",
            response_model=RunStatusResponse,
        )

    async def request_experiment_report(
        self, experiment_id: str, force: bool = False
    ) -> ExperimentReportResponse:
        """Request background generation of an experiment's report (by ID or name)."""
        return await self._request(
            "POST",
            f"/experiments/{experiment_id}/report",
            params={"force": force},
            response_model=ExperimentReportResponse,
        )

    async def get_experiment_report(
        self, experiment_id: str, normalize_auc_values: bool
    ) -> ExperimentReportResponse:
        """Get the current report status/contents (by ID or name).

        Returns a status wrapper; ``report`` is populated only once generation completes.
        """
        return await self._request(
            "GET",
            f"/experiments/{experiment_id}/report",
            params={"normalize_auc_values": normalize_auc_values},
            response_model=ExperimentReportResponse,
        )

    async def wait_for_report(
        self,
        experiment_id: str,
        normalize_auc_values: bool,
        *,
        force: bool = False,
        poll_interval: float = 3.0,
        timeout: float | None = None,
        on_progress: "Callable[[ExperimentReportResponse], None] | None" = None,
    ) -> ExperimentReport:
        """Request generation, poll until ready, and return the report.

        Args:
            experiment_id: The experiment ID (or name) to report on.
            normalize_auc_values: Apply cross-run AUC normalization at read time.
            force: Discard any existing report and regenerate.
            poll_interval: Seconds between polls.
            timeout: Max seconds to wait before giving up. None = no limit.
            on_progress: Optional callback invoked with the status wrapper on each poll.

        Returns:
            The completed ExperimentReport.

        Raises:
            ServerError: If report generation fails.
            TimeoutError: If the report is not ready within ``timeout`` seconds.
        """
        await self.request_experiment_report(experiment_id, force=force)

        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            resp = await self.get_experiment_report(experiment_id, normalize_auc_values)

            if on_progress:
                on_progress(resp)

            if resp.status == ReportStatus.COMPLETED and resp.report is not None:
                return resp.report
            if resp.status == ReportStatus.FAILED:
                raise ServerError(
                    f"Report generation failed: {resp.error}",
                    status_code=500,
                    error_code="REPORT_GENERATION_FAILED",
                )
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError(f"Report for {experiment_id} not ready within {timeout}s")

            await asyncio.sleep(poll_interval)

    async def wait_for_experiment(
        self,
        experiment_id: str,
        *,
        poll_interval: float = 7.0,
        timeout: float | None = None,
        on_progress: "Callable[[ExperimentStatusResponse], None] | None" = None,
    ) -> ExperimentStatusResponse:
        """Poll an experiment until it reaches a terminal state.

        Args:
            experiment_id: The experiment ID to poll.
            poll_interval: Seconds between polls.
            timeout: Max seconds to wait. None = no limit.
            on_progress: Optional callback invoked with the status object on each poll.

        Returns:
            The final ExperimentStatusResponse object.

        Raises:
            TimeoutError: If timeout is reached before the experiment finishes.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            status = await self.get_experiment_status(experiment_id)

            if on_progress:
                on_progress(status)

            if status.status in [ExperimentStatus.COMPLETED, ExperimentStatus.CANCELLED]:
                return status

            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError(f"Experiment {experiment_id} did not finish within {timeout}s")

            await asyncio.sleep(poll_interval)
