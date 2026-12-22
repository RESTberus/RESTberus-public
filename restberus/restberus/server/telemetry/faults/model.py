"""Typed data model for fault deduplication."""

from dataclasses import dataclass
from enum import StrEnum

TracePath = tuple[tuple[str, str], ...]


class FaultDedupAlgorithm(StrEnum):
    """Strategy used to deduplicate 5XX faults.

    ``PAYLOAD_ONLY`` merges visible faults by response-body similarity.
    ``OPERATION_ONLY`` keys visible faults by their entry operation.
    ``TRACE_PAYLOAD`` matches faults by trace path and body similarity.
    ``TRACE_OPERATION`` matches faults with trace spans by trace path and entry
    operation, and applies ``OPERATION_ONLY`` to faults without them.
    ``HYBRID`` applies ``TRACE_PAYLOAD`` to faults with trace spans and
    ``OPERATION_ONLY`` to faults without them.
    """

    PAYLOAD_ONLY = "payload_only"
    OPERATION_ONLY = "operation_only"
    TRACE_PAYLOAD = "trace_payload"
    TRACE_OPERATION = "trace_operation"
    HYBRID = "hybrid"


@dataclass(frozen=True, slots=True)
class FaultCounts:
    """Unique 5XX fault counts reported by a deduplication strategy."""

    unique: int = 0
    target: int = 0
    downstream: int = 0
    hidden: int = 0

    def __add__(self, other: "FaultCounts") -> "FaultCounts":
        return FaultCounts(
            unique=self.unique + other.unique,
            target=self.target + other.target,
            downstream=self.downstream + other.downstream,
            hidden=self.hidden + other.hidden,
        )


@dataclass(frozen=True, slots=True)
class FaultOrigin:
    """The service, operation, and status where a fault originated."""

    service: str
    operation: str | None
    status: int


@dataclass(frozen=True, slots=True)
class FaultSignature:
    """Identity of a single fault observation.

    Visible faults carry ``body_words``; hidden faults do not.
    ``traced`` marks observations that carry a genuine 5XX origin span.
    """

    origin: FaultOrigin
    trace_path: TracePath | None
    body_words: frozenset[str] | None
    traced: bool = False


@dataclass(slots=True)
class FaultBucket:
    """A group of deduplicated fault observations."""

    signature: FaultSignature
    statuses: set[int]
    origins: set[FaultOrigin]
    count: int
    has_visible: bool = False
