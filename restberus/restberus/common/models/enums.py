from enum import StrEnum


class ExperimentStatus(StrEnum):
    """Terminal and non-terminal states for an experiment."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class RunStatus(StrEnum):
    """Execution phases for a single run."""

    PENDING = "pending"
    DEPLOYING = "deploying"
    RUNNING_TOOL = "running_tool"
    COMPLETED = "completed"
    FAILED = "failed"


class ReportStatus(StrEnum):
    """Generation states for a persisted experiment report."""

    PENDING = "pending"
    GENERATING = "generating"
    COMPLETED = "completed"
    FAILED = "failed"
