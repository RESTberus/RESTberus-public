"""Request models."""

from pydantic import BaseModel, Field

__all__ = ["StartExperimentRequest", "MergeExperimentRequest"]


class StartExperimentRequest(BaseModel):
    """Request to start a new experiment."""

    name: str
    tools: list[str]
    api_ids: list[str]
    interaction_budget: int = Field(ge=1000)
    runs_per_combination: int = Field(ge=1)
    max_parallel_runs: int = Field(ge=1, le=30)
    seed: int = Field(default=42, ge=0)
    set_tool_execution_seed: bool = True


class MergeExperimentRequest(BaseModel):
    """Request to merge source experiments into a target experiment."""

    target_id: str
    source_ids: list[str]
