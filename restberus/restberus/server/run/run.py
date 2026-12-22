from pydantic import Field

from restberus.common.models.base import APIId, BaseRun
from restberus.server.deployment.deployment_config import DeploymentConfig

__all__ = [
    "Run",
]


class Run(BaseRun):
    """In-memory state for a single (tool x api_server x repetition) execution."""

    namespace: str
    api_id: APIId
    deployment_config: DeploymentConfig
    tool_name: str
    interaction_budget: int

    started_at: int | None = None
    ended_at: int | None = None
    errors: list[str] = Field(default_factory=list)

    @property
    def chart_name(self) -> str:
        """Return the chart name for this run."""
        return self.api_id.chart

    @property
    def system_name(self) -> str:
        """Return the system name for this run."""
        return self.api_id.system

    def add_error(self, error_msg: str) -> None:
        """Add an error message to the run."""
        self.errors.append(error_msg)
