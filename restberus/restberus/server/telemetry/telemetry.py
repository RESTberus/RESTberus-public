"""Models for telemetry and aggregated metrics snapshots."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, field_validator

__all__ = [
    "TrafficEntry",
    "TrafficCursor",
    "PullResponse",
    "SidecarRestartWarning",
    "CodeCoverageSample",
    "CodeCoveragePercentage",
    "AggregatedMetrics",
    "TraceSpan",
    "SpanKind",
    "Trace",
    "canonicalize_request_id",
]

_UUID_VERSION_INDEX = 14
_UUID_LENGTH = 36


def canonicalize_request_id(request_id: str) -> str:
    """Normalize an Envoy request-id to its canonical UUIDv4 form.

    Envoy overwrites the UUID version bit (15th char) of request-id to encode its trace-sampling decision.
    Non-UUID-shaped strings are returned unchanged.
    """
    if len(request_id) != _UUID_LENGTH or request_id[_UUID_VERSION_INDEX] == "4":
        return request_id
    return f"{request_id[:_UUID_VERSION_INDEX]}4{request_id[_UUID_VERSION_INDEX + 1 :]}"


class TrafficEntry(BaseModel, frozen=True):
    """A single HTTP request/response log entry captured from Envoy."""

    service_name: str
    timestamp: float
    method: str
    path: str
    status: int
    request_id: str
    res_body: str


@dataclass(frozen=True)
class TrafficCursor:
    """Position in a capture sidecar's record buffer."""

    epoch: str
    seq: int


@dataclass
class PullResponse:
    """Raw response from a capture sidecar's pull endpoint."""

    epoch: str
    records: list[dict]


@dataclass(frozen=True)
class SidecarRestartWarning:
    """Signals that a capture sidecar restarted, potentially losing buffered traffic."""

    pod_name: str
    namespace: str
    old_epoch: str
    new_epoch: str


class CodeCoverageSample(BaseModel, frozen=True):
    """Raw code coverage metrics counts."""

    covered_branches: int
    missed_branches: int
    covered_lines: int
    missed_lines: int
    covered_methods: int
    missed_methods: int
    timestamp: float
    service_name: str


class CodeCoveragePercentage(BaseModel, frozen=True):
    """Calculated code coverage percentages."""

    branch_coverage: float
    line_coverage: float
    method_coverage: float

    @staticmethod
    def _calculate_coverage_percentage(covered: int, missed: int) -> float:
        total = covered + missed
        return (covered / total) if total > 0 else 0.0

    @classmethod
    def from_sample(cls, sample: CodeCoverageSample) -> Self:
        """Calculate percentages from sample."""
        return cls(
            branch_coverage=cls._calculate_coverage_percentage(
                sample.covered_branches, sample.missed_branches
            ),
            line_coverage=cls._calculate_coverage_percentage(
                sample.covered_lines, sample.missed_lines
            ),
            method_coverage=cls._calculate_coverage_percentage(
                sample.covered_methods, sample.missed_methods
            ),
        )


class AggregatedMetrics(BaseModel, frozen=True):
    """Higher-level metrics calculated one telemetry snapshot."""

    total_requests: int
    code_coverage: CodeCoveragePercentage

    requests_2xx: int
    requests_4xx: int
    requests_5xx: int
    requests_400: int
    requests_401: int
    requests_403: int
    requests_404: int
    requests_500: int
    requests_503: int
    requests_504: int

    operation_coverage_count: int
    operation_coverage_percentage: float
    total_operations: int

    unique_faults_5xx: int
    downstream_unique_faults_5xx: int = 0
    target_unique_faults_5xx: int = 0
    hidden_unique_faults_5xx: int = 0


class SpanKind(StrEnum):
    """Role of a trace span."""

    SERVER = "server"
    CLIENT = "client"
    PRODUCER = "producer"
    CONSUMER = "consumer"
    INTERNAL = "internal"


class TraceSpan(BaseModel, frozen=True):
    """A single span from a distributed trace."""

    trace_id: str
    span_id: str
    request_id: str
    service_name: str
    status_code: int | None
    method: str | None
    path: str | None
    start_time_us: int
    duration_us: int
    parent_span_id: str | None = None
    kind: SpanKind | None = None
    peer_ip: str | None = None

    @field_validator("request_id", mode="after")
    @classmethod
    def _canonicalize_request_id(cls, value: str) -> str:
        """Normalize Envoy's request_id."""
        return canonicalize_request_id(value)

    @property
    def is_egress(self) -> bool:
        """Whether this span is a client/egress record of a call into another service."""
        return self.kind == SpanKind.CLIENT


class Trace(BaseModel, frozen=True):
    """A collection of spans forming a distributed trace."""

    trace_id: str
    spans: list[TraceSpan]
