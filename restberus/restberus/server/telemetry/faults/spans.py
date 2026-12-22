"""Span classification and trace-path extraction for fault deduplication."""

import re
from collections.abc import Mapping, Sequence

from restberus.server.telemetry.faults.model import TracePath
from restberus.server.telemetry.operation_matcher import OperationMatcher
from restberus.server.telemetry.telemetry import TraceSpan

HTTP_STATUS_5XX_MIN = 500
HTTP_STATUS_5XX_MAX = 600

_VOLATILE_SEGMENT: re.Pattern[str] = re.compile(
    r"[+-]?(?:\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)"
    r"|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


def is_5xx(status: int | None) -> bool:
    """Whether a status code is in the 5XX range."""
    return status is not None and HTTP_STATUS_5XX_MIN <= status < HTTP_STATUS_5XX_MAX


class SpanClassifier:
    """Matcher-aware span classification for trace analysis."""

    def __init__(self, matchers: Mapping[str, OperationMatcher] | None = None) -> None:
        self._matchers = matchers

    @staticmethod
    def _template_path(path: str) -> str:
        """Replace per-request id segments in a path string with {param}."""
        return "/".join(
            "{param}" if _VOLATILE_SEGMENT.fullmatch(segment) else segment
            for segment in path.split("/")
        )

    def resolve_operation_key(self, service_name: str, method: str | None, path: str | None) -> str:
        """Lowercased operation identifier, OAS-templated when possible.

        Accepts raw values (not a span) for use with traffic entries.
        """
        if self._matchers and method and path:
            matcher = self._matchers.get(service_name)
            if matcher is not None:
                template = matcher.match_template(method, path)
                if template is not None:
                    return template.lower()
                # Own-service lenient recovery: a fuzzed path-param value containing
                # '/' fails strict matching; the guarded lenient pass (single hit
                # only) resolves it back to the templated operation.
                hits = matcher.match_templates_lenient(method, path)
                if len(hits) == 1:
                    return next(iter(hits)).lower()
        if method and path:
            return self._template_path(f"{method} {path}").lower()
        if path:
            return self._template_path(path).lower()
        return service_name.lower()

    def operation_key(self, span: TraceSpan) -> str:
        """Lowercased operation identifier, OAS-templated when possible."""
        return self.resolve_operation_key(span.service_name, span.method, span.path)

    @staticmethod
    def is_propagation_span(span: TraceSpan, spans: Sequence[TraceSpan]) -> bool:
        """Whether a failing span merely propagates a deeper failure.

        A synchronous caller span temporally contains the callee it waits on. A
        failing span that temporally contains another failing, non-egress span is
        a propagator, not an origin.
        """
        span_end = span.start_time_us + span.duration_us
        for other in spans:
            if other is span:
                continue
            if not (is_5xx(other.status_code) and other.parent_span_id and not other.is_egress):
                continue
            # Strict-earlier start breaks ties so identical-timing spans never eliminate
            # each other (which would drop a genuine fault).
            if (
                span.start_time_us < other.start_time_us
                and span_end >= other.start_time_us + other.duration_us
            ):
                return True
        return False

    def trace_path(self, spans: Sequence[TraceSpan]) -> TracePath:
        """Build an ordered trace path signature from a list of spans.

        Spans are sorted by ``start_time_us`` to preserve call order;
        ``span_id`` breaks ties for determinism. Client/egress spans are excluded:
        the callee's server span already carries the authoritative, own-service
        templated operation, so including the caller-side mirror only duplicates it.
        """
        sorted_spans = sorted(
            (s for s in spans if not s.is_egress),
            key=lambda s: (s.start_time_us, s.span_id),
        )
        return tuple((s.service_name.lower(), self.operation_key(s)) for s in sorted_spans)

    def origin_to_root_path(self, spans: Sequence[TraceSpan], origin_span: TraceSpan) -> TracePath:
        """Build the path from the origin span up to the root via ``parent_span_id``.

        Egress/client spans are traversed (so the chain can continue upward) but
        excluded from the output path. If a ``parent_span_id`` points to a span
        not present in *spans* (partial trace), the path is silently truncated.
        """
        span_by_id: dict[str, TraceSpan] = {s.span_id: s for s in spans}
        path: list[tuple[str, str]] = []
        current: TraceSpan | None = origin_span
        while current is not None:
            if not current.is_egress:
                path.append((current.service_name.lower(), self.operation_key(current)))
            current = span_by_id.get(current.parent_span_id) if current.parent_span_id else None
        return tuple(path)

    @staticmethod
    def originating_5xx_span(spans: Sequence[TraceSpan] | None) -> TraceSpan | None:
        """The deepest 5XX span in the trace (latest ``start_time_us``).

        Returns the span object (not just its service name) so the caller can
        build a full ``FaultOrigin``.
        """
        if not spans:
            return None
        error_spans = [s for s in spans if is_5xx(s.status_code) and not s.is_egress]
        if not error_spans:
            return None
        return max(error_spans, key=lambda s: s.start_time_us)
