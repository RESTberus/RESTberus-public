"""Response models."""

from pydantic import BaseModel, Field

from restberus.common.models.base import APIId
from restberus.common.models.enums import ExperimentStatus, ReportStatus, RunStatus
from restberus.common.models.experiment_report import ExperimentReport

__all__ = [
    "ServiceEndpoint",
    "RunStatusResponse",
    "ExperimentStatusResponse",
    "ExperimentSummary",
    "ExperimentListResponse",
    "ExperimentReportResponse",
    "CleanupResponse",
]


class ServiceEndpoint(BaseModel):
    """API representation of a discovered in-cluster service endpoint."""

    service_name: str
    cluster_ip: str
    port: int
    url: str


class RunStatusResponse(BaseModel):
    """Status of an individual run."""

    id: str
    tool_name: str
    api_id: APIId
    repetition: int
    retry_count: int = 0
    status: RunStatus
    started_at: int | None = None
    ended_at: int | None = None
    errors: list[str] = Field(default_factory=list)


class ExperimentStatusResponse(BaseModel):
    """Detailed status of an experiment."""

    id: str
    name: str
    status: ExperimentStatus
    started_at: int | None = None
    ended_at: int | None = None
    runs: list[RunStatusResponse] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    progress: float = Field(default=0.0, ge=0.0, le=100.0)


class ExperimentSummary(BaseModel):
    """Lightweight summary for listing experiments."""

    id: str
    name: str
    status: ExperimentStatus
    started_at: int
    run_count: int
    completed_count: int


class ExperimentListResponse(BaseModel):
    """List of all experiments."""

    experiments: list[ExperimentSummary]


class ExperimentReportResponse(BaseModel):
    """Generation status (and, when ready, contents) of an experiment report.

    Reports are generated in the background; clients poll until ``status`` is terminal
    (``completed`` or ``failed``). ``report`` is populated only when ``completed``.
    """

    experiment_id: str
    status: ReportStatus
    error: str | None = None
    report: ExperimentReport | None = None


class CleanupResponse(BaseModel):
    """Result of deleting an experiment's under-budget runs.

    With ``dry_run`` no runs are deleted; ``deleted_runs``/``deleted_run_ids`` preview what
    would be removed.
    """

    experiment_id: str
    dry_run: bool = False
    deleted_runs: int
    deleted_run_ids: list[str] = Field(default_factory=list)
