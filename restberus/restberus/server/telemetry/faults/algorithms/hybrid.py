"""Hybrid deduplication: trace+payload when traced, operation-only otherwise."""

from restberus.server.telemetry.faults.algorithms.base import FaultContext
from restberus.server.telemetry.faults.algorithms.operation_only import OperationOnlyDedup
from restberus.server.telemetry.faults.algorithms.trace_payload import TracePayloadDedup
from restberus.server.telemetry.faults.model import FaultCounts
from restberus.server.telemetry.telemetry import TraceSpan, TrafficEntry

__all__ = ["HybridDedup"]


class HybridDedup:
    """Chooses the evidence each fault carries.

    Faults with trace spans go to ``TracePayloadDedup``, faults without spans go
    to ``OperationOnlyDedup``. The two partitions never share a bucket.
    """

    def __init__(self, context: FaultContext) -> None:
        self._traced = TracePayloadDedup(context)
        self._untraced = OperationOnlyDedup(context)

    def add_visible(self, entry: TrafficEntry, trace_spans: list[TraceSpan] | None) -> None:
        """Record a client-visible 5XX response."""
        if trace_spans:
            self._traced.add_visible(entry, trace_spans)
        else:
            self._untraced.add_visible(entry, trace_spans)

    def add_hidden(self, trace_spans: list[TraceSpan]) -> None:
        """Record downstream 5XX spans behind a non-5XX response."""
        self._traced.add_hidden(trace_spans)

    def counts(self) -> FaultCounts:
        """Unique fault counts observed so far."""
        return self._traced.counts() + self._untraced.counts()
