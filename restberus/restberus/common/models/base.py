import re
from typing import Literal, Self

from pydantic import BaseModel

from .enums import ExperimentStatus, RunStatus

__all__ = [
    "APIId",
    "BaseRun",
    "BaseExperiment",
]

# chart is either a concrete name or a standalone "*" wildcard (no "*" inside a name).
_API_ID_RE = re.compile(r"^[a-z0-9-]+/(\*|[a-z0-9-]+)$")


class APIId(BaseModel, frozen=True):
    """Unique identifier for a API deployment."""

    system: str
    chart: str | Literal["*"]

    def __str__(self) -> str:
        return f"{self.system}/{self.chart}"

    def __repr__(self) -> str:
        return f"(system={self.system}, chart={self.chart})"

    @classmethod
    def from_str(cls, api: str) -> Self:
        """Create an APIId from a 'system/chart' string."""
        if not _API_ID_RE.match(api):
            raise ValueError(f"Invalid API ID format: {api}")
        system, chart = api.split("/", 1)
        return cls(system=system, chart=chart)

    def is_generic(self) -> bool:
        """Check if the APIId is a wildcard identifier."""
        return self.chart == "*"


class BaseRun(BaseModel):
    """Base model for a single run execution."""

    id: str
    experiment_id: str
    api_id: APIId
    tool_name: str
    repetition: int
    retry_count: int = 0
    tool_execution_seed: int | None = None
    status: RunStatus = RunStatus.PENDING


class BaseExperiment(BaseModel):
    """Base model for experiment state, without in-memory execution details."""

    id: str
    name: str
    status: ExperimentStatus = ExperimentStatus.PENDING
