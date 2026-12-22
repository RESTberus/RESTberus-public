"""System-wide OpenAPI operation coverage from captured traffic and traces."""

from collections.abc import Mapping

from restberus.server.telemetry.operation_matcher import OperationMatcher
from restberus.server.telemetry.telemetry import TraceSpan, TrafficEntry


class OASCoverageAnalyzer:
    """Counts OpenAPI operations covered across every service in the system.

    The target service's operations are covered by 2xx tool-facing traffic; every
    service's operations (target and downstream) are additionally covered by 2xx
    trace spans, so a downstream operation exercised only via an internal call still
    counts. Covered operation indices are tracked per service, so the same operation
    seen through multiple sources is counted once.
    """

    def __init__(
        self, service_matchers: Mapping[str, OperationMatcher], target_service: str
    ) -> None:
        """Initialize with the system's per-service matchers.

        Args:
            service_matchers: Mapping of service name to that service's matcher.
            target_service: Service name that tool-facing traffic is directed at.
        """
        self._matchers = {name.lower(): m for name, m in service_matchers.items()}
        self._target = target_service.lower()
        self._covered: dict[str, set[int]] = {name: set() for name in self._matchers}
        self._seen_traces: set[str] = set()

    def add_entry(self, entry: TrafficEntry) -> None:
        """Cover a target operation from a tool-facing traffic entry.

        Only 2xx responses count; matching against the target service's matcher.

        Args:
            entry: The traffic entry to analyze.
        """
        if not (200 <= entry.status < 300):
            return
        self._cover(self._target, entry.method, entry.path)

    def add_trace(self, spans: list[TraceSpan], trace_id: str | None = None) -> None:
        """Cover operations from a trace's spans (target and downstream services).

        Each span with a 2xx ``status_code`` covers an operation of its own service.
        Traces are deduped by ``trace_id`` so a trace shared by several entries is
        walked once.

        Args:
            spans: The spans of one trace.
            trace_id: The trace identifier, used to skip already-processed traces.
        """
        if trace_id is not None:
            if trace_id in self._seen_traces:
                return
            self._seen_traces.add(trace_id)
        for span in spans:
            status = span.status_code
            if status is None or not (200 <= status < 300):
                continue
            if span.method and span.path:
                # span.service_name is already lowercased + suffix-stripped by the
                # TraceSpan validator (telemetry.py::_normalize_service_name).
                self._cover(span.service_name, span.method, span.path)

    def _cover(self, service: str, method: str, path: str) -> None:
        """Record the operation index matched for ``(service, method, path)``, if any."""
        matcher = self._matchers.get(service)
        if matcher is None:
            return
        idx = matcher.match_index(method, path)
        if idx is not None:
            self._covered[service].add(idx)

    def get_coverage(self) -> tuple[int, float, int]:
        """Get the current system-wide coverage statistics.

        Returns:
            Tuple of (covered_operations_count, coverage_percentage, total_operations),
            summed across every service.
        """
        total_ops = sum(m.operation_count for m in self._matchers.values())
        covered_count = sum(len(covered) for covered in self._covered.values())
        percentage = (covered_count / total_ops) if total_ops > 0 else 0.0
        percentage = round(percentage * 100, 2)
        return covered_count, percentage, total_ops
