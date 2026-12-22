from dataclasses import dataclass
from enum import StrEnum
from typing import Self

__all__ = ["JobState", "JobOutcome", "ToolRunResourceNames"]


class JobState(StrEnum):
    """State of a Kubernetes Job."""

    RUNNING = "running"
    COMPLETE = "complete"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class JobOutcome:
    """Job status parsed from Kubernetes Job conditions."""

    state: JobState
    reason: str | None = None
    message: str | None = None


@dataclass(frozen=True, slots=True)
class ToolRunResourceNames:
    """Immutable set of k8s resource names for tool run."""

    job: str
    oas_config_map: str
    wrapper_config_map: str
    dictionary_config_map: str | None

    @classmethod
    def for_job(cls, job_name: str, *, has_dictionary: bool) -> Self:
        """Derive the resource names for ``job_name``.

        Args:
            job_name: The Kubernetes Job name.
            has_dictionary: Whether the run includes a parameter dictionary ConfigMap.
        """
        return cls(
            job=job_name,
            oas_config_map=f"{job_name}-oas",
            wrapper_config_map=f"{job_name}-wrapper",
            dictionary_config_map=f"{job_name}-dict" if has_dictionary else None,
        )
