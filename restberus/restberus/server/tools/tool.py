from dataclasses import dataclass, field
from pathlib import Path

__all__ = [
    "Tool",
    "ToolRunRequest",
    "ToolRuntimeResources",
]


@dataclass(slots=True)
class Tool:
    """Represents a tool.

    Attributes:
        env: Static environment variables declared in the tool's ``config.json``. They are
            defaults: the values restberus injects (``TARGET_URL``, the budgets,
            ``RANDOM_SEED``) and a run's ``extra_env`` both take precedence.
    """

    name: str
    image: str
    dir: Path
    wrapper_path: Path
    runtime_resources: ToolRuntimeResources
    env: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class ToolRuntimeResources:
    """Limits and requirements for tool run."""

    cpu_limit: str
    cpu_request: str
    memory_limit: str
    memory_request: str


@dataclass(slots=True)
class ToolRunRequest:
    """Request parameters for a single tool execution.

    Attributes:
        tool: The name of the tool to run.
        target_url: The internal Kubernetes URL of the target microservice
        namespace: The Kubernetes namespace to deploy the Job into.
        oas_content: The raw OpenAPI JSON specification string.
        dictionary_content: Optional dictionary containing per-API parameter values to inject into the tool
        interaction_budget: The maximum number of interactions the tool is allowed to perform.
        timeout_seconds: Time limit for the tool run.
        enforce_timeout: Whether to apply the timeout_seconds limit.
        execution_seed: Random seed to pass as an env var for reproducibility .
        image_pull_policy: Kubernetes imagePullPolicy for the tool container.
        extra_env: Optional extra environment variables to pass to the container.
    """

    tool: str
    target_url: str
    namespace: str
    oas_content: str
    enable_tracing: bool
    interaction_budget: int
    dictionary_content: str | None = None
    timeout_seconds: int | None = None
    enforce_timeout: bool = True
    image_pull_policy: str = "IfNotPresent"
    execution_seed: int | None = None
    job_backoff_limit: int = 3
    extra_env: dict[str, str] = field(default_factory=dict)
