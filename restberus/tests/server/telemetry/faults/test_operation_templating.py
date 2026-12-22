"""Trace-path operation templating across service boundaries.

Regression tests for fault-dedup inflation caused by client/egress spans. A downstream
call is recorded twice: a server span under the callee (templates against its own spec)
and a client span under the *caller* whose path is still the callee's endpoint. Templating
must resolve such a path against the service that owns it, otherwise the raw path parameter
value leaks into the trace-path hard gate and splits one logical fault into many.
"""

from restberus.server.telemetry.faults import FaultAnalyzer
from restberus.server.telemetry.operation_matcher import OperationMatcher
from restberus.server.telemetry.telemetry import SpanKind, TraceSpan

from ._helpers import _entry

# Identical across every entry so only the trace path can distinguish buckets.
_BODY = '{"status":500,"error":"Internal Server Error","message":""}'


def _matchers():
    return {
        "ts-basic-service": OperationMatcher(
            {"paths": {"/api/v1/basicservice/basic/travel": {"get": {}}}}
        ),
        "ts-station-service": OperationMatcher(
            {"paths": {"/api/v1/stationservice/stations/id/{stationNameForId}": {"get": {}}}}
        ),
        "ts-train-service": OperationMatcher(
            {"paths": {"/api/v1/trainservice/trains/{id}": {"get": {}}}}
        ),
        "ts-order-service": OperationMatcher(
            {"paths": {"/api/v1/orderservice/order/{orderId}": {"get": {}}}}
        ),
    }


def _span(service, op, *, start=0, status=None, parent=None, span_id="", duration=0, kind=None):
    method, path = op.split(" ", 1)
    return TraceSpan(
        trace_id="t",
        span_id=span_id,
        request_id="",
        service_name=service,
        status_code=status,
        method=method,
        path=path,
        start_time_us=start,
        duration_us=duration,
        parent_span_id=parent,
        kind=kind,
    )


def _root(t, span_id):
    """The target's own entry (server) span returning the fault."""
    return _span(
        "ts-basic-service",
        "GET /api/v1/basicservice/basic/travel",
        start=t,
        status=500,
        span_id=span_id,
        kind=SpanKind.SERVER,
    )


def _call(caller, callee, op, t, span_id, parent, status_code=200):
    """A downstream call as a (client span under caller, server span under callee) pair.

    The caller-side span is a CLIENT/egress record; the callee-side span is the SERVER
    span that owns the path. Egress is identified by span kind, so the kinds are set
    explicitly here as real Jaeger spans carry them.
    """
    return [
        _span(
            caller,
            op,
            start=t,
            status=status_code,
            parent=parent,
            span_id=span_id,
            kind=SpanKind.CLIENT,
        ),
        _span(
            callee,
            op,
            start=t + 1,
            status=status_code,
            parent=span_id,
            span_id=span_id + "b",
            kind=SpanKind.SERVER,
        ),
    ]


def _ok_root(t, span_id):
    """The target's own entry (server) span that returned 2XX (a hidden-fault trace)."""
    return _span(
        "ts-basic-service",
        "GET /api/v1/basicservice/basic/travel",
        start=t,
        status=200,
        span_id=span_id,
        kind=SpanKind.SERVER,
    )


def _server(service, op, t, dur, span_id, parent):
    """A callee server span (its own service owns the path) failing with 500."""
    return _span(
        service,
        op,
        start=t,
        status=500,
        parent=parent,
        span_id=span_id,
        duration=dur,
        kind=SpanKind.SERVER,
    )


def test_client_span_templated_against_owning_service():
    """Same body + same templated path, only a downstream path-param value differs -> 1 fault."""
    analyzer = FaultAnalyzer("ts-basic-service", operation_matchers=_matchers())

    spans1 = [
        _root(10, "s1"),
        *_call(
            "ts-basic-service",
            "ts-station-service",
            "GET /api/v1/stationservice/stations/id/shanghai",
            20,
            "s2",
            "s1",
        ),
    ]
    spans2 = [
        _root(40, "s5"),
        *_call(
            "ts-basic-service",
            "ts-station-service",
            "GET /api/v1/stationservice/stations/id/beijing",
            50,
            "s6",
            "s5",
        ),
    ]

    analyzer.add_entry(_entry(500, _BODY), spans1)
    analyzer.add_entry(_entry(500, _BODY), spans2)

    assert analyzer.get_unique_faults_5xx() == 1


def test_untemplated_without_matchers_merges_on_same_traced_origin_service():
    """Without matchers, identical error bodies sharing a downstream 5XX origin service merge."""
    analyzer = FaultAnalyzer("ts-basic-service")  # no operation_matchers

    spans1 = [
        _root(10, "s1"),
        *_call(
            "ts-basic-service",
            "ts-station-service",
            "GET /api/v1/stationservice/stations/id/shanghai",
            20,
            "s2",
            "s1",
            status_code=500,
        ),
    ]
    spans2 = [
        _root(40, "s5"),
        *_call(
            "ts-basic-service",
            "ts-station-service",
            "GET /api/v1/stationservice/stations/id/beijing",
            50,
            "s6",
            "s5",
            status_code=500,
        ),
    ]

    analyzer.add_entry(_entry(500, _BODY), spans1)
    analyzer.add_entry(_entry(500, _BODY), spans2)

    assert analyzer.get_unique_faults_5xx() == 1


def test_untemplated_without_matchers_dissimilar_bodies_splits():
    """Without matchers, dissimilar error bodies sharing a downstream origin service split."""
    analyzer = FaultAnalyzer("ts-basic-service")  # no operation_matchers

    spans1 = [
        _root(10, "s1"),
        *_call(
            "ts-basic-service",
            "ts-station-service",
            "GET /api/v1/stationservice/stations/id/shanghai",
            20,
            "s2",
            "s1",
            status_code=500,
        ),
    ]
    spans2 = [
        _root(40, "s5"),
        *_call(
            "ts-basic-service",
            "ts-station-service",
            "GET /api/v1/stationservice/stations/id/beijing",
            50,
            "s6",
            "s5",
            status_code=500,
        ),
    ]

    analyzer.add_entry(_entry(500, '{"error": "Database error"}'), spans1)
    analyzer.add_entry(_entry(500, '{"error": "Socket timeout"}'), spans2)

    assert analyzer.get_unique_faults_5xx() == 2


def test_distinct_downstream_endpoints_stay_separate():
    """Downstream-originated faults with different services stay separate."""
    analyzer = FaultAnalyzer("ts-basic-service", operation_matchers=_matchers())

    spans1 = [
        _root(10, "s1"),
        *_call(
            "ts-basic-service",
            "ts-station-service",
            "GET /api/v1/stationservice/stations/id/shanghai",
            20,
            "s2",
            "s1",
            status_code=500,
        ),
    ]
    spans2 = [
        _root(40, "s5"),
        *_call(
            "ts-basic-service",
            "ts-train-service",
            "GET /api/v1/trainservice/trains/g1234",
            50,
            "s6",
            "s5",
            status_code=500,
        ),
    ]

    analyzer.add_entry(_entry(500, _BODY), spans1)
    analyzer.add_entry(_entry(500, _BODY), spans2)

    assert analyzer.get_unique_faults_5xx() == 2


def test_own_service_span_still_templates():
    """The pre-existing own-service templating path is preserved."""
    analyzer = FaultAnalyzer("ts-train-service", operation_matchers=_matchers())

    spans1 = [
        _span(
            "ts-train-service",
            "GET /api/v1/trainservice/trains/g1234",
            start=10,
            status=500,
            span_id="s1",
        )
    ]
    spans2 = [
        _span(
            "ts-train-service",
            "GET /api/v1/trainservice/trains/k5678",
            start=10,
            status=500,
            span_id="s1",
        )
    ]

    analyzer.add_entry(_entry(500, _BODY), spans1)
    analyzer.add_entry(_entry(500, _BODY), spans2)

    assert analyzer.get_unique_faults_5xx() == 1


def test_downstream_visible_fault_dedup():
    """A downstream-origin 500 dedups across path-param values for both total and downstream."""
    analyzer = FaultAnalyzer("ts-basic-service", operation_matchers=_matchers())

    # Deepest 5XX span is the train server span -> fault origin is downstream of the target.
    spans1 = [
        _root(10, "s1"),
        *_call(
            "ts-basic-service",
            "ts-train-service",
            "GET /api/v1/trainservice/trains/g1234",
            20,
            "s2",
            "s1",
            status_code=500,
        ),
    ]
    spans2 = [
        _root(40, "s5"),
        *_call(
            "ts-basic-service",
            "ts-train-service",
            "GET /api/v1/trainservice/trains/k5678",
            50,
            "s6",
            "s5",
            status_code=500,
        ),
    ]

    analyzer.add_entry(_entry(500, _BODY), spans1)
    analyzer.add_entry(_entry(500, _BODY), spans2)

    assert analyzer.get_unique_faults_5xx() == 1
    assert analyzer.get_downstream_unique_faults_5xx() == 1


def test_hidden_egress_twin_skipped():
    """A hidden 500 recorded as a (caller client span, callee server span) pair must count
    once, attributed to the callee - the caller-side egress twin is dropped."""
    analyzer = FaultAnalyzer("ts-basic-service", operation_matchers=_matchers())

    spans = [
        _ok_root(10, "s1"),
        *_call(
            "ts-basic-service",
            "ts-order-service",
            "GET /api/v1/orderservice/order/abc",
            20,
            "s2",
            "s1",
            status_code=500,
        ),
    ]

    analyzer.add_entry(_entry(200, "OK"), spans)

    assert analyzer.get_unique_faults_5xx() == 1
    assert analyzer.get_downstream_unique_faults_5xx() == 1


def test_hidden_egress_twin_skipped_without_matchers():
    """Egress is now identified by span kind, not by OAS ownership, so the caller-side
    client twin is dropped even when no matchers are configured -> a single hidden fault."""
    analyzer = FaultAnalyzer("ts-basic-service")  # no operation_matchers

    spans = [
        _ok_root(10, "s1"),
        *_call(
            "ts-basic-service",
            "ts-order-service",
            "GET /api/v1/orderservice/order/abc",
            20,
            "s2",
            "s1",
            status_code=500,
        ),
    ]

    analyzer.add_entry(_entry(200, "OK"), spans)

    assert analyzer.get_unique_faults_5xx() == 1


def test_hidden_distinct_downstream_endpoints_stay_separate():
    """The egress skip drops only exact twins; genuinely distinct downstream endpoints
    remain separate hidden faults."""
    analyzer = FaultAnalyzer("ts-basic-service", operation_matchers=_matchers())

    spans1 = [
        _ok_root(10, "s1"),
        *_call(
            "ts-basic-service",
            "ts-order-service",
            "GET /api/v1/orderservice/order/abc",
            20,
            "s2",
            "s1",
            status_code=500,
        ),
    ]
    spans2 = [
        _ok_root(40, "s5"),
        *_call(
            "ts-basic-service",
            "ts-station-service",
            "GET /api/v1/stationservice/stations/id/shanghai",
            50,
            "s6",
            "s5",
            status_code=500,
        ),
    ]

    analyzer.add_entry(_entry(200, "OK"), spans1)
    analyzer.add_entry(_entry(200, "OK"), spans2)

    assert analyzer.get_unique_faults_5xx() == 2
    assert analyzer.get_downstream_unique_faults_5xx() == 2


def test_slash_junk_param_recovered():
    """Fuzzer values containing '/' (URL, date) fail strict but recover via the lenient pass.

    Both downstream train ids span slashes, so the slash-bounded strict matcher cannot
    template them; the guarded lenient fallback resolves both to ``trains/{id}``, giving one
    shared trace path -> a single bucket instead of two singletons.
    """
    analyzer = FaultAnalyzer("ts-basic-service", operation_matchers=_matchers())

    spans1 = [
        _root(10, "s1"),
        *_call(
            "ts-basic-service",
            "ts-train-service",
            "GET /api/v1/trainservice/trains/http://a.com/x/",
            20,
            "s2",
            "s1",
            status_code=500,
        ),
    ]
    spans2 = [
        _root(40, "s5"),
        *_call(
            "ts-basic-service",
            "ts-train-service",
            "GET /api/v1/trainservice/trains/2019/12/09",
            50,
            "s6",
            "s5",
            status_code=500,
        ),
    ]

    analyzer.add_entry(_entry(500, _BODY), spans1)
    analyzer.add_entry(_entry(500, _BODY), spans2)

    assert analyzer.get_unique_faults_5xx() == 1


def test_ambiguous_slash_junk_not_merged():
    """The lenient fallback must NOT merge when >1 template matches (safety guard).

    A naive slash-greedy matcher would map both junk paths to the ``/order/{orderId}``
    catch-all and collapse two genuinely-distinct endpoints into one bucket. The uniqueness
    guard rejects the ambiguous match, falls back to the raw operation_name, and keeps them
    separate.
    """
    order = {
        "ts-order-service": OperationMatcher(
            {
                "paths": {
                    "/api/v1/orderservice/order/{orderId}": {"get": {}},
                    "/api/v1/orderservice/order/security/{checkDate}/{accountId}": {"get": {}},
                    "/api/v1/orderservice/order/status/{orderId}/{status}": {"get": {}},
                }
            }
        )
    }
    analyzer = FaultAnalyzer("ts-order-service", operation_matchers=order)

    spans1 = [
        _span(
            "ts-order-service",
            "GET /api/v1/orderservice/order/security/a/b/c",
            start=10,
            status=500,
            span_id="s1",
        )
    ]
    spans2 = [
        _span(
            "ts-order-service",
            "GET /api/v1/orderservice/order/status/d/e/f",
            start=10,
            status=500,
            span_id="s1",
        )
    ]

    analyzer.add_entry(_entry(500, _BODY), spans1)
    analyzer.add_entry(_entry(500, _BODY), spans2)

    assert analyzer.get_unique_faults_5xx() == 2


def test_hidden_propagation_chain_collapses_to_origin():
    """A failing outer span that temporally contains a deeper failing span propagates it;
    only the innermost (origin) hidden fault is counted."""
    analyzer = FaultAnalyzer("ts-basic-service", operation_matchers=_matchers())

    spans = [
        _ok_root(5, "s0"),
        # Outer station failure spans [10, 110]; contains the order failure -> propagator.
        _server(
            "ts-station-service",
            "GET /api/v1/stationservice/stations/id/shanghai",
            10,
            100,
            "sA",
            "s0",
        ),
        # Inner order failure spans [30, 40] -> the true origin.
        _server("ts-order-service", "GET /api/v1/orderservice/order/abc", 30, 10, "sB", "sA"),
    ]
    analyzer.add_entry(_entry(200, "OK"), spans)

    assert analyzer.get_unique_faults_5xx() == 1
    assert analyzer.get_downstream_unique_faults_5xx() == 1


def test_hidden_independent_failures_stay_separate():
    """Two failing spans with non-overlapping windows are independent (neither contains the
    other) and stay distinct hidden faults."""
    analyzer = FaultAnalyzer("ts-basic-service", operation_matchers=_matchers())

    spans = [
        _ok_root(5, "s0"),
        _server(
            "ts-station-service",
            "GET /api/v1/stationservice/stations/id/shanghai",
            10,
            5,
            "sA",
            "s0",
        ),
        _server("ts-order-service", "GET /api/v1/orderservice/order/abc", 30, 5, "sB", "s0"),
    ]
    analyzer.add_entry(_entry(200, "OK"), spans)

    assert analyzer.get_unique_faults_5xx() == 2


def test_hidden_single_failure_unchanged():
    """A lone failing server span is an origin and must be kept."""
    analyzer = FaultAnalyzer("ts-basic-service", operation_matchers=_matchers())

    spans = [
        _ok_root(5, "s0"),
        _server("ts-order-service", "GET /api/v1/orderservice/order/abc", 10, 5, "sA", "s0"),
    ]
    analyzer.add_entry(_entry(200, "OK"), spans)

    assert analyzer.get_unique_faults_5xx() == 1


def test_partial_trace_path_merges_with_full():
    """A truncated origin-to-root path merges with the full path via subset compatibility."""
    analyzer = FaultAnalyzer("ts-basic-service", operation_matchers=_matchers())

    # Full trace: basic(500) + train(500) with complete parent chain
    spans_full = [
        _root(10, "s1"),
        *_call(
            "ts-basic-service",
            "ts-train-service",
            "GET /api/v1/trainservice/trains/g1234",
            20,
            "s2",
            "s1",
            status_code=500,
        ),
    ]

    # Partial trace: train(500) but the client span (s2) and root span (s1) are missing
    spans_partial = [
        _span(
            "ts-train-service",
            "GET /api/v1/trainservice/trains/k5678",
            start=30,
            status=500,
            parent="s2",
            span_id="s3",
        ),
    ]

    analyzer.add_entry(_entry(500, _BODY), spans_full)
    analyzer.add_entry(_entry(500, _BODY), spans_partial)

    assert analyzer.get_unique_faults_5xx() == 1


def test_span_multiplicity_does_not_inflate():
    """Different station lookup counts produce the same origin-to-root path -> 1 bucket."""
    analyzer = FaultAnalyzer("ts-basic-service", operation_matchers=_matchers())

    # Entry 1: basic(500) + station(x2, 500) + train(500)
    spans1 = [
        _root(10, "s1"),
        *_call(
            "ts-basic-service",
            "ts-station-service",
            "GET /api/v1/stationservice/stations/id/stationA",
            20,
            "s2",
            "s1",
            status_code=500,
        ),
        *_call(
            "ts-basic-service",
            "ts-station-service",
            "GET /api/v1/stationservice/stations/id/stationB",
            30,
            "s3",
            "s1",
            status_code=500,
        ),
        *_call(
            "ts-basic-service",
            "ts-train-service",
            "GET /api/v1/trainservice/trains/g1234",
            40,
            "s4",
            "s1",
            status_code=500,
        ),
    ]

    # Entry 2: basic(500) + station(x1, 500) + train(500)
    spans2 = [
        _root(60, "s5"),
        *_call(
            "ts-basic-service",
            "ts-station-service",
            "GET /api/v1/stationservice/stations/id/stationC",
            70,
            "s6",
            "s5",
            status_code=500,
        ),
        *_call(
            "ts-basic-service",
            "ts-train-service",
            "GET /api/v1/trainservice/trains/k5678",
            80,
            "s7",
            "s5",
            status_code=500,
        ),
    ]

    analyzer.add_entry(_entry(500, _BODY), spans1)
    analyzer.add_entry(_entry(500, _BODY), spans2)

    assert analyzer.get_unique_faults_5xx() == 1
