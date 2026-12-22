from restberus.server.telemetry.oas_coverage_analyzer import (
    OASCoverageAnalyzer,
)
from restberus.server.telemetry.operation_matcher import OperationMatcher
from restberus.server.telemetry.telemetry import TraceSpan
from tests._fixtures.factories import make_traffic_entry

_TARGET_SPEC = {
    "paths": {"/api/v1/users": {"get": {}, "post": {}}, "/api/v1/users/{id}": {"get": {}}}
}
_PRICE_SPEC = {"paths": {"/api/v1/priceservice/prices/{routeId}/{trainType}": {"get": {}}}}


def _create_span(service_name: str, method: str, path: str, status_code: int) -> TraceSpan:
    return TraceSpan(
        service_name=service_name,
        method=method,
        path=path,
        status_code=status_code,
        span_id="s1",
        trace_id="t1",
        request_id="r1",
        duration_us=100,
        start_time_us=0,
    )


def _analyzer() -> OASCoverageAnalyzer:
    matchers = {
        "ts-basic-service": OperationMatcher(_TARGET_SPEC),
        "ts-price-service": OperationMatcher(_PRICE_SPEC),
    }
    return OASCoverageAnalyzer(matchers, target_service="ts-basic-service")


def test_total_is_sum_across_all_services():
    # 3 target ops + 1 downstream op
    covered, _pct, total = _analyzer().get_coverage()
    assert total == 4
    assert covered == 0


def test_target_traffic_covers_target_ops():
    analyzer = _analyzer()
    analyzer.add_entry(make_traffic_entry(method="GET", path="/api/v1/users", status=200))
    analyzer.add_entry(make_traffic_entry(method="GET", path="/api/v1/users/123", status=200))
    covered, _pct, total = analyzer.get_coverage()
    assert (covered, total) == (2, 4)


def test_non_2xx_traffic_not_counted():
    analyzer = _analyzer()
    analyzer.add_entry(make_traffic_entry(method="POST", path="/api/v1/users", status=400))
    covered, _pct, _total = analyzer.get_coverage()
    assert covered == 0


def test_downstream_span_covers_downstream_op():
    analyzer = _analyzer()
    span = _create_span(
        "ts-price-service",
        method="GET",
        path="/api/v1/priceservice/prices/r1/GaoTie",
        status_code=200,
    )
    analyzer.add_trace([span], trace_id="t1")
    covered, _pct, total = analyzer.get_coverage()
    assert (covered, total) == (1, 4)


def test_unknown_service_span_ignored():
    analyzer = _analyzer()
    span = _create_span("ts-unknown-service", "GET", "/whatever", status_code=200)
    analyzer.add_trace([span], trace_id="t1")
    assert analyzer.get_coverage()[0] == 0


def test_traffic_and_spans_combine_without_double_counting():
    analyzer = _analyzer()
    # Target op via traffic AND via a root span -> counted once; plus one downstream op.
    analyzer.add_entry(make_traffic_entry(method="GET", path="/api/v1/users/123", status=200))
    analyzer.add_trace(
        [
            _create_span("ts-basic-service", "GET", "/api/v1/users/123", status_code=200),
            _create_span(
                "ts-price-service", "GET", "/api/v1/priceservice/prices/r1/GaoTie", status_code=200
            ),
        ],
        trace_id="t1",
    )
    covered, _pct, total = analyzer.get_coverage()
    assert (covered, total) == (2, 4)
