"""Pluggable fault deduplication strategies."""

from collections.abc import Callable

from restberus.server.telemetry.faults.algorithms.base import FaultContext, FaultDeduplicator
from restberus.server.telemetry.faults.algorithms.hybrid import HybridDedup
from restberus.server.telemetry.faults.algorithms.operation_only import OperationOnlyDedup
from restberus.server.telemetry.faults.algorithms.payload_only import PayloadOnlyDedup
from restberus.server.telemetry.faults.algorithms.trace_operation import TraceOperationDedup
from restberus.server.telemetry.faults.algorithms.trace_payload import TracePayloadDedup
from restberus.server.telemetry.faults.model import FaultDedupAlgorithm

__all__ = ["FaultContext", "FaultDeduplicator", "build_deduplicator"]

_REGISTRY: dict[FaultDedupAlgorithm, Callable[[FaultContext], FaultDeduplicator]] = {
    FaultDedupAlgorithm.PAYLOAD_ONLY: PayloadOnlyDedup,
    FaultDedupAlgorithm.OPERATION_ONLY: OperationOnlyDedup,
    FaultDedupAlgorithm.TRACE_PAYLOAD: TracePayloadDedup,
    FaultDedupAlgorithm.TRACE_OPERATION: TraceOperationDedup,
    FaultDedupAlgorithm.HYBRID: HybridDedup,
}


def build_deduplicator(algorithm: FaultDedupAlgorithm, context: FaultContext) -> FaultDeduplicator:
    """Instantiate the strategy registered for ``algorithm``."""
    return _REGISTRY[algorithm](context)
