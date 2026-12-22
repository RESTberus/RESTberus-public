"""In-memory models for experiment and run state."""

from asyncio import Task
from dataclasses import dataclass, field

from pydantic import BaseModel, Field, field_validator

from restberus.common.models.base import APIId, BaseExperiment
from restberus.common.models.enums import ExperimentStatus, RunStatus
from restberus.server.run.run import Run

__all__ = [
    "Experiment",
    "ExperimentStatus",
    "ExperimentConfig",
    "ExperimentListing",
    "ActiveExperiment",
    "RunStatus",
]


@dataclass(slots=True)
class ActiveExperiment:
    """An experiment currently being executed."""

    experiment: Experiment
    task: Task
    #: Per-run dispatch tasks, tracked so cancellation can tear them all down.
    run_tasks: list[Task] = field(default_factory=list)


class ExperimentConfig(BaseModel):
    """Configuration for an experiment execution."""

    tools: list[str] = Field(description="List of tool names to run.")
    api_ids: list[APIId] = Field(description="List of api server identifiers.")
    interaction_budget: int = Field(
        default=10000, ge=1000, description="Target captured interactions per tool run."
    )
    max_parallel_runs: int = Field(default=3, ge=1, le=30, description="Concurrency limit.")
    runs_per_combination: int = Field(default=1, ge=1, description="Statistical repetitions.")
    seed: int = Field(default=42, ge=0, description="Seed for run-order shuffle.")
    set_tool_execution_seed: bool = Field(
        default=True,
        description="Whether to set the tool_execution_seed for each run for reproducibility.",
    )

    @field_validator(
        "tools",
        "api_ids",
    )
    def _non_empty_list(cls, v):
        if not v:
            raise ValueError("List cannot be empty")
        return v

    @field_validator("interaction_budget", "max_parallel_runs", "runs_per_combination")
    def _positive_int(cls, v):
        if v <= 0:
            raise ValueError("Value must be positive")
        return v


class Experiment(BaseExperiment):
    """In-memory state for a full experiment orchestration."""

    config: ExperimentConfig
    runs: list[Run] = Field(default_factory=list)
    started_at: int | None = None
    ended_at: int | None = None
    errors: list[str] = Field(default_factory=list)

    def add_error(self, error_msg: str) -> None:
        """Add an error message to the experiment."""
        self.errors.append(error_msg)


@dataclass(frozen=True, slots=True)
class ExperimentListing:
    """An experiment paired with its run counts, for list views."""

    experiment: Experiment
    run_count: int
    completed_count: int
