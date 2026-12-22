"""Regression tests for fault-dedup inflation on fuzzed path-parameter echoes.

Fuzzed path-parameter values (UUIDs, dates, random strings) are echoed back by
services in both the ``path`` field and the ``message`` of Spring error bodies.
When those values leak into the body signature, one logical fault fragments into
one bucket per fuzzed value. These tests assert the request-context
normalization strips those echoes while keeping genuinely distinct errors apart.
"""

import json

from restberus.server.telemetry.faults import FaultAnalyzer
from restberus.server.telemetry.operation_matcher import OperationMatcher
from restberus.server.telemetry.telemetry import TrafficEntry

_TS_ORDER = {
    "ts-order-service": OperationMatcher(
        {
            "paths": {
                "/api/v1/orderservice/order/{orderId}": {"get": {}},
                "/api/v1/orderservice/order/{travelDate}/{trainNumber}": {"get": {}},
            }
        }
    )
}


def _spring(exception, message, path, trace="java stack trace"):
    return json.dumps(
        {
            "timestamp": "2026-09-06T23:45:26.474+00:00",
            "status": 500,
            "error": "Internal Server Error",
            "exception": exception,
            "message": message,
            "path": path,
            "trace": trace,
        }
    )


def _req(method, path, body, status=500):
    return TrafficEntry(
        service_name="ts-order-service",
        timestamp=0.0,
        method=method,
        path=path,
        status=status,
        request_id="",
        res_body=body,
    )


def test_uuid_path_param_values_merge():
    """Same IllegalArgumentException across different fuzzed orderId values -> 1 bucket."""
    analyzer = FaultAnalyzer("ts-order-service", operation_matchers=_TS_ORDER)
    for order_id in ("knotgrass", "aello", "6c228km7", "newspeak"):
        body = _spring(
            "java.lang.IllegalArgumentException",
            f'Invalid UUID string: "{order_id}"',
            f"/api/v1/orderservice/order/{order_id}",
        )
        analyzer.add_entry(_req("GET", f"/api/v1/orderservice/order/{order_id}", body))

    assert analyzer.get_unique_faults_5xx() == 1


def test_date_path_param_values_merge():
    """Same ParseException across different fuzzed travel dates -> 1 bucket."""
    analyzer = FaultAnalyzer("ts-order-service", operation_matchers=_TS_ORDER)
    for train_number in ("20180705", "20011214", "1788737046403"):
        path = f"/api/v1/orderservice/order/{train_number}/NG"
        body = _spring(
            "java.text.ParseException",
            f'Unparseable date: "{train_number}"',
            path,
        )
        analyzer.add_entry(_req("GET", path, body))

    assert analyzer.get_unique_faults_5xx() == 1


def test_urlencoded_param_values_merge():
    """Values URL-encoded in the path but decoded in the message still merge."""
    analyzer = FaultAnalyzer("ts-order-service", operation_matchers=_TS_ORDER)
    for date in ("20180705%2010%3A00%3A00", "20160801%2014%3A32%3A20"):
        decoded = json.loads(json.dumps({"d": date}))["d"].replace("%3A", ":").replace("%20", " ")
        path = f"/api/v1/orderservice/order/{date}/G9998"
        body = _spring(
            "java.text.ParseException",
            f'Unparseable date: "{decoded}"',
            path,
        )
        analyzer.add_entry(_req("GET", path, body))

    assert analyzer.get_unique_faults_5xx() == 1


def test_distinct_exception_types_stay_separate():
    """Different exception types with distinct messages remain separate buckets."""
    analyzer = FaultAnalyzer("ts-order-service", operation_matchers=_TS_ORDER)
    analyzer.add_entry(
        _req(
            "GET",
            "/api/v1/orderservice/order/abc",
            _spring(
                "java.lang.IllegalArgumentException",
                "Invalid UUID string: abc",
                "/api/v1/orderservice/order/abc",
            ),
        )
    )
    analyzer.add_entry(
        _req(
            "GET",
            "/api/v1/orderservice/order/abc",
            _spring(
                "java.text.ParseException",
                "Unparseable date: 20180705",
                "/api/v1/orderservice/order/abc",
            ),
        )
    )

    assert analyzer.get_unique_faults_5xx() == 2


def test_distinct_messages_stay_separate():
    """Genuinely different message content remains separate after echo normalization."""
    analyzer = FaultAnalyzer("ts-order-service", operation_matchers=_TS_ORDER)
    analyzer.add_entry(
        _req(
            "GET",
            "/api/v1/orderservice/order/abc",
            _spring(
                "java.lang.Exception",
                "Database connection refused",
                "/api/v1/orderservice/order/abc",
            ),
        )
    )
    analyzer.add_entry(
        _req(
            "GET",
            "/api/v1/orderservice/order/abc",
            _spring(
                "java.lang.Exception",
                "NullPointerException at Foo",
                "/api/v1/orderservice/order/abc",
            ),
        )
    )

    assert analyzer.get_unique_faults_5xx() == 2


def test_extract_path_params_captures_values():
    """extract_path_params returns the template and mapped concrete values."""
    matcher = _TS_ORDER["ts-order-service"]
    template, params = matcher.extract_path_params("GET", "/api/v1/orderservice/order/20180705/NG")
    assert template == "/api/v1/orderservice/order/{travelDate}/{trainNumber}"
    assert params == {"travelDate": "20180705", "trainNumber": "NG"}

    assert matcher.extract_path_params("GET", "/api/v1/other") is None
