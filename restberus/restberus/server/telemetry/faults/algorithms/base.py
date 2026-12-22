"""Shared context and protocol for fault deduplication strategies."""

from dataclasses import dataclass
from typing import Protocol

from restberus.server.telemetry.faults.body_signature import extract_words
from restberus.server.telemetry.faults.model import FaultCounts, FaultOrigin, FaultSignature
from restberus.server.telemetry.faults.spans import SpanClassifier
from restberus.server.telemetry.operation_matcher import OperationMatcher
from restberus.server.telemetry.telemetry import TraceSpan, TrafficEntry

__all__ = ["FaultContext", "FaultDeduplicator"]


@dataclass(frozen=True, slots=True)
class FaultContext:
    """Target-service settings and helpers shared by all strategies."""

    service_name: str
    classifier: SpanClassifier
    operation_matcher: OperationMatcher | None
    threshold: float

    @property
    def target(self) -> str:
        """Lowercased target service name."""
        return self.service_name.lower()

    def body_words(self, entry: TrafficEntry) -> frozenset[str]:
        """Normalized response-body tokens of a visible fault."""
        return extract_words(
            self.service_name,
            entry.res_body,
            request_method=entry.method,
            request_path=entry.path,
            operation_matcher=self.operation_matcher,
        )

    def entry_operation(self, entry: TrafficEntry) -> str:
        """Templated operation key of the request that hit the target."""
        return self.classifier.resolve_operation_key(self.target, entry.method, entry.path)

    def untraced_signature(self, entry: TrafficEntry) -> FaultSignature:
        """Signature of a visible fault matched on its body alone."""
        return FaultSignature(
            FaultOrigin(self.target, None, entry.status),
            trace_path=None,
            body_words=self.body_words(entry),
        )


class FaultDeduplicator(Protocol):
    """A strategy that buckets 5XX faults and reports unique counts."""

    def add_visible(self, entry: TrafficEntry, trace_spans: list[TraceSpan] | None) -> None:
        """Record a client-visible 5XX response."""
        ...

    def add_hidden(self, trace_spans: list[TraceSpan]) -> None:
        """Record downstream 5XX spans behind a non-5XX response."""
        ...

    def counts(self) -> FaultCounts:
        """Unique fault counts observed so far."""
        ...
