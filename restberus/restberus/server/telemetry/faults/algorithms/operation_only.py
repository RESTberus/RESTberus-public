"""Operation-only deduplication: one unique fault per failing entry operation."""

from restberus.server.telemetry.faults.algorithms.base import FaultContext
from restberus.server.telemetry.faults.model import FaultCounts
from restberus.server.telemetry.telemetry import TraceSpan, TrafficEntry

__all__ = ["OperationOnlyDedup"]


class OperationOnlyDedup:
    """Keys visible faults by their entry operation, ignoring body and traces."""

    def __init__(self, context: FaultContext) -> None:
        self._context = context
        self._operations: set[str] = set()

    def add_visible(self, entry: TrafficEntry, trace_spans: list[TraceSpan] | None) -> None:
        """Record a client-visible 5XX response."""
        self._operations.add(self._context.entry_operation(entry))

    def add_hidden(self, trace_spans: list[TraceSpan]) -> None:
        """Record downstream 5XX spans behind a non-5XX response."""

    def counts(self) -> FaultCounts:
        """Unique fault counts observed so far."""
        unique = len(self._operations)
        return FaultCounts(unique=unique, target=unique)
