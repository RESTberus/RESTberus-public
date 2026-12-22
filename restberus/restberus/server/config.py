"""Global server configuration."""

from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from restberus.server.telemetry.faults.model import FaultDedupAlgorithm

__all__ = ["Settings"]


base_dir = Path(__file__).parent.parent.parent.parent


class Settings(BaseSettings):
    """Global server configuration.

    All settings can be overridden via environment variables with the RB_ prefix
    """

    # Core
    helm_binary: str = "helm"
    helm_base_path: Path = base_dir / "helm"
    kubeconfig: Path | None = None
    log_level: str = "INFO"
    logs_directory: Path = Path("logs/")
    listen_port: int = 8000
    listen_address: str = "127.0.0.1"
    k8s_prefix: str = "rb"

    # Persistence
    database_url: str = "sqlite:///data/jobs.sqlite3"
    schema_directory: Path = base_dir / "restberus" / "schema"

    # Istio
    istio_namespace: str = "istio-system"

    # Traffic capture (in-pod mitmproxy sidecar drained via the kube-apiserver proxy).
    capture_proxy_port: int = Field(default=9092, ge=1, le=65535)
    capture_drain_port: int = Field(default=9093, ge=1, le=65535)
    capture_max_buffer_records: int = Field(default=2000, ge=1)
    capture_max_body_bytes: int = Field(default=512 * 1024, ge=1024)

    # Tracing
    jaeger_service_name: str = "tracing"
    jaeger_service_port: int = 80
    jaeger_query_max_retries: int = 3
    jaeger_query_retry_base_delay: float = 2.0

    # Run configuration
    deployment_timeout_seconds: int = 300
    api_startup_wait_time_seconds: int = 60
    readiness_poll_seconds: int = 3
    max_run_attempts: int = Field(
        default=1, ge=1, le=10, description="Max attempts to retry a failed run."
    )
    run_start_stagger_seconds: float = Field(
        default=5.0,
        ge=0.0,
        description="Delay in seconds between starting concurrent runs to stagger cluster deployment load.",
    )

    # Tool runner
    tool_executables_path: Path = base_dir / "tools"
    specs_path: Path = base_dir / "specs"
    tool_job_max_restarts: int = Field(
        default=3,
        ge=0,
        le=10,
        description="Max number of K8s pod restarts for a tool Job (backoff_limit).",
    )
    tool_timeout_seconds: int = Field(
        default=3600 * 4,
        ge=60,
        le=3600 * 12,
        description="Timeout for tool execution.",
    )
    tool_timeout_enabled: bool = True

    # Pod log collection (SUT app containers + tool Job pods, gzip files on disk)
    pod_logs_enabled: bool = True
    pod_logs_dir: Path = Path("data/logs")
    pod_log_max_bytes_per_container: int = Field(default=5 * 1024 * 1024 * 1024, ge=1024)

    # Tool resource limits
    tool_default_cpu_limit: str = "8"
    tool_default_memory_limit: str = "8Gi"
    tool_default_cpu_request: str = "1"
    tool_default_memory_request: str = "2Gi"

    # Metrics collection and processing
    coverage_enabled: bool = True
    # This is a best effort target, usually it's limited by the number of services, k8s cluster load, disk performance, etc.
    coverage_samples_per_minute: int = Field(default=12, ge=1, le=60)
    traffic_collection_interval_seconds: int = Field(default=20, ge=5, le=300)
    default_jaccard_threshold: float = Field(default=0.7, ge=0.1, le=1.0)
    sample_step: int = Field(default=100, ge=1, le=1000)
    default_interaction_budget: int = Field(
        default=10000,
        ge=1,
        description="Interaction cap applied when aggregating a run's telemetry into a report.",
    )
    downstream_fault_detection_enabled: bool = True
    fault_dedup_algorithm: FaultDedupAlgorithm = FaultDedupAlgorithm.HYBRID

    model_config = SettingsConfigDict(
        env_prefix="RB_",
        env_file=".env",
        env_file_encoding="utf-8",
    )
