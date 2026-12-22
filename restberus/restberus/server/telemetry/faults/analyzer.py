"""FaultAnalyzer facade - routes traffic entries and spans to a dedup strategy."""

from collections.abc import Mapping

from restberus.server.telemetry.faults.algorithms import FaultContext, build_deduplicator
from restberus.server.telemetry.faults.model import FaultDedupAlgorithm
from restberus.server.telemetry.faults.spans import SpanClassifier, is_5xx
from restberus.server.telemetry.operation_matcher import OperationMatcher
from restberus.server.telemetry.telemetry import TraceSpan, TrafficEntry


class FaultAnalyzer:
    """Buckets 5XX server errors with a configurable deduplication algorithm.

    Visible 5XX responses and hidden internal 5XX faults are forwarded to the
    strategy selected by ``algorithm``.
    """

    def __init__(
        self,
        service_name: str,
        operation_matchers: Mapping[str, OperationMatcher] | None = None,
        threshold: float = 0.7,
        detect_hidden_faults: bool = True,
        algorithm: FaultDedupAlgorithm = FaultDedupAlgorithm.TRACE_PAYLOAD,
    ) -> None:
        """Initialize with service-specific similarity threshold.

        Args:
            service_name: Identifier for service-specific preprocessing and thresholds.
            operation_matchers: Optional mapping of service name to that service's
                OperationMatcher for OAS-based operation templating.
            threshold: Jaccard similarity threshold (0-1) for body-Jaccard bucket merging.
            detect_hidden_faults: When False, skip hidden (downstream-only) 5XX
                detection from trace spans; only client-visible 5XX are analyzed.
            algorithm: Deduplication strategy used to bucket faults.
        """
        self.service_name = service_name
        self._detect_hidden_faults = detect_hidden_faults
        matchers = dict(operation_matchers or {})
        context = FaultContext(
            service_name=service_name,
            classifier=SpanClassifier(operation_matchers),
            operation_matcher=matchers.get(service_name.lower()),
            threshold=threshold,
        )
        self._dedup = build_deduplicator(algorithm, context)

    def add_entry(self, entry: TrafficEntry, trace_spans: list[TraceSpan] | None = None) -> None:
        """Add a single traffic entry to the fault state.

        Args:
            entry: The traffic entry to analyze.
            trace_spans: Optional list of TraceSpan objects associated with the entry.
        """
        if is_5xx(entry.status):
            self._dedup.add_visible(entry, trace_spans)
        elif trace_spans and self._detect_hidden_faults:
            self._dedup.add_hidden(trace_spans)

    def get_unique_faults_5xx(self) -> int:
        """Total number of unique 5XX fault buckets."""
        return self._dedup.counts().unique

    def get_downstream_unique_faults_5xx(self) -> int:
        """Unique 5XX faults originating downstream of the target."""
        return self._dedup.counts().downstream

    def get_target_unique_faults_5xx(self) -> int:
        """Unique 5XX faults originating in the target service."""
        return self._dedup.counts().target

    def get_hidden_unique_faults_5xx(self) -> int:
        """Unique hidden (trace-only, not client-visible) 5XX faults."""
        return self._dedup.counts().hidden
