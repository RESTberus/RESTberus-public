"""Trace+operation deduplication: trace path and entry operation, no response body."""

from restberus.server.telemetry.faults.algorithms.base import FaultContext
from restberus.server.telemetry.faults.algorithms.hybrid import HybridDedup
from restberus.server.telemetry.faults.algorithms.trace_payload import TracePayloadDedup
from restberus.server.telemetry.telemetry import TrafficEntry

__all__ = ["TraceOperationDedup"]


class TraceEntryOperationDedup(TracePayloadDedup):
    """``TracePayloadDedup`` with the response body replaced by the entry operation.

    The operation key is the only compared token, so the Jaccard similarity of two
    traced visible faults is 1 for the same entry operation and 0 otherwise.
    """

    def payload_words(self, entry: TrafficEntry) -> frozenset[str]:
        """The entry operation key as the single compared token."""
        return frozenset({self._context.entry_operation(entry)})


class TraceOperationDedup(HybridDedup):
    """Matches traced faults by trace path and entry operation, never by body.

    Faults with trace spans go to ``TraceEntryOperationDedup``, faults without
    spans go to ``OperationOnlyDedup``. The two partitions never share a bucket.
    """

    def __init__(self, context: FaultContext) -> None:
        super().__init__(context)
        self._traced = TraceEntryOperationDedup(context)
