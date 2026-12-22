from dataclasses import dataclass

__all__ = [
    "PodStatusSummary",
    "ServiceEndpointInfo",
]


@dataclass(slots=True)
class PodStatusSummary:
    """Snapshot of a single pod's status."""

    name: str
    phase: str
    ready: bool
    conditions: list[str]
    container_ready: dict[str, bool]
    sidecar_ready: dict[str, bool]


@dataclass(slots=True)
class ServiceEndpointInfo:
    """Information for a discovered in-cluster service endpoint."""

    service_name: str
    cluster_ip: str
    port: int
    url: str
