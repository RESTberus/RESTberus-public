"""Trace+payload deduplication: trace path and origin, refined by body similarity."""

from restberus.server.telemetry.faults.algorithms.base import FaultContext
from restberus.server.telemetry.faults.model import FaultCounts, FaultOrigin, FaultSignature
from restberus.server.telemetry.faults.spans import is_5xx
from restberus.server.telemetry.faults.store import FaultStore
from restberus.server.telemetry.telemetry import TraceSpan, TrafficEntry

__all__ = ["TracePayloadDedup"]


class TracePayloadDedup:
    """Buckets visible and hidden faults through one ``FaultStore``.

    Faults without trace spans fall back to body similarity.
    """

    def __init__(self, context: FaultContext) -> None:
        self._context = context
        self._store = FaultStore(context.threshold, target=context.target)

    def add_visible(self, entry: TrafficEntry, trace_spans: list[TraceSpan] | None) -> None:
        """Record a client-visible 5XX response."""
        if not trace_spans:
            self._store.add(self._context.untraced_signature(entry), observed_status=entry.status)
            return

        classifier = self._context.classifier
        target = self._context.target
        osp = classifier.originating_5xx_span(trace_spans)

        if osp is not None:
            assert osp.status_code is not None
            origin = FaultOrigin(
                osp.service_name.lower(),
                classifier.operation_key(osp),
                osp.status_code,
            )
            trace_path = classifier.origin_to_root_path(trace_spans, osp)
            traced = True
        else:
            entry_op = self._context.entry_operation(entry)
            origin = FaultOrigin(target, entry_op, entry.status)
            trace_path = ((target, entry_op),)
            traced = False

        sig = FaultSignature(origin, trace_path, self.payload_words(entry), traced=traced)
        self._store.add(sig, observed_status=entry.status)

    def payload_words(self, entry: TrafficEntry) -> frozenset[str]:
        """Tokens compared by Jaccard similarity for traced visible faults: the body words."""
        return self._context.body_words(entry)

    def add_hidden(self, trace_spans: list[TraceSpan]) -> None:
        """Record downstream 5XX spans behind a non-5XX response."""
        has_hidden = any(is_5xx(s.status_code) and s.parent_span_id for s in trace_spans)
        if not has_hidden:
            return

        classifier = self._context.classifier
        for span in trace_spans:
            if (
                is_5xx(span.status_code)
                and span.parent_span_id
                and not span.is_egress
                and not classifier.is_propagation_span(span, trace_spans)
            ):
                assert span.status_code is not None
                origin = FaultOrigin(
                    span.service_name.lower(),
                    classifier.operation_key(span),
                    span.status_code,
                )
                trace_path = classifier.origin_to_root_path(trace_spans, span)
                sig = FaultSignature(origin, trace_path, body_words=None, traced=True)
                self._store.add(sig, observed_status=span.status_code)

    def counts(self) -> FaultCounts:
        """Unique fault counts observed so far."""
        return FaultCounts(
            unique=self._store.unique_faults_5xx(),
            target=self._store.target_unique_faults_5xx(),
            downstream=self._store.downstream_unique_faults_5xx(),
            hidden=self._store.hidden_unique_faults_5xx(),
        )
