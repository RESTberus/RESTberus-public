"""Payload-only deduplication: response-body similarity, as in RESTgym."""

from restberus.server.telemetry.faults.algorithms.base import FaultContext
from restberus.server.telemetry.faults.model import FaultCounts
from restberus.server.telemetry.faults.store import FaultStore
from restberus.server.telemetry.telemetry import TraceSpan, TrafficEntry

__all__ = ["PayloadOnlyDedup"]


class PayloadOnlyDedup:
    """Merges visible faults whose bodies reach the Jaccard threshold, ignoring traces."""

    def __init__(self, context: FaultContext) -> None:
        self._context = context
        self._store = FaultStore(context.threshold, target=context.target)

    def add_visible(self, entry: TrafficEntry, trace_spans: list[TraceSpan] | None) -> None:
        """Record a client-visible 5XX response."""
        self._store.add(self._context.untraced_signature(entry), observed_status=entry.status)

    def add_hidden(self, trace_spans: list[TraceSpan]) -> None:
        """Record downstream 5XX spans behind a non-5XX response."""

    def counts(self) -> FaultCounts:
        """Unique fault counts observed so far."""
        unique = self._store.unique_faults_5xx()
        return FaultCounts(unique=unique, target=unique)
