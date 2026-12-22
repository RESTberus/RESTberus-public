"""Server-side API models with validation logic."""

from typing import Any

from pydantic import field_validator

from restberus.common.models.dto.requests import (
    StartExperimentRequest as BaseStartExperimentRequest,
)
from restberus.common.models.dto.responses import (
    CleanupResponse,
    ExperimentListResponse,
    ExperimentReportResponse,
    ExperimentStatusResponse,
    ExperimentSummary,
    RunStatusResponse,
    ServiceEndpoint,
)
from restberus.common.models.enums import ExperimentStatus, RunStatus


class StartExperimentRequest(BaseStartExperimentRequest):
    """Server-side version of StartExperimentRequest with validation logic."""

    @field_validator("tools", "api_ids", mode="before")
    @classmethod
    def normalize(cls, lst: Any) -> Any:
        """Normalize tool names and keep backward-compatible aliases."""
        if not isinstance(lst, list):
            return lst

        normalized: list[str] = []
        for v in lst:
            if not isinstance(v, str):
                normalized.append(v)
                continue

            n = v.strip().lower()
            normalized.append(n)
        return normalized


# Re-export other models for backward compatibility in the server package
__all__ = [
    "ExperimentStatus",
    "RunStatus",
    "StartExperimentRequest",
    "ServiceEndpoint",
    "RunStatusResponse",
    "ExperimentStatusResponse",
    "ExperimentReportResponse",
    "ExperimentSummary",
    "ExperimentListResponse",
    "CleanupResponse",
]
