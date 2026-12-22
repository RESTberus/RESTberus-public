import pytest

from restberus.server.telemetry.faults import FaultAnalyzer
from tests.server.telemetry.faults._helpers import _entry


@pytest.mark.parametrize(
    "bodies,expected_buckets",
    [
        pytest.param(
            [
                "database connection failed",
                "database connection failed timeout",
                "null pointer exception in checkout",
            ],
            2,
            id="similar_then_distinct",
        ),
        pytest.param(["", "   "], 1, id="empty_and_whitespace_fallback_to_500"),
    ],
)
def test_body_only_jaccard(bodies, expected_buckets):
    """Without trace data, bucket count is determined by body Jaccard alone.

    `similar_then_distinct` exercises the "similar bodies merge, dissimilar bodies split"
    path. `empty_and_whitespace_fallback_to_500` exercises restgym's `{"500"}` fallback
    tokenization for empty/whitespace bodies (Jaccard 1.0 → same bucket).
    """
    analyzer = FaultAnalyzer("test-api")
    for body in bodies:
        analyzer.add_entry(_entry(500, body))

    assert analyzer.get_unique_faults_5xx() == expected_buckets


_SPRING_BOOT_TEMPLATE = (
    '{{"timestamp":"{ts}","status":500,"error":"Internal Server Error",'
    '"message":"","path":"/api/v1/basicservice/basic/travel"}}'
)
_SPRING_BOOT_TIMESTAMPS = [
    _SPRING_BOOT_TEMPLATE.format(ts="2026-05-18T15:15:13.415+00:00"),
    _SPRING_BOOT_TEMPLATE.format(ts="2026-05-18T15:15:14.213+00:00"),
    _SPRING_BOOT_TEMPLATE.format(ts="2026-05-18T15:15:21.236+00:00"),
]
_HTML_BODY = "<html><body>500 Internal Server Error</body></html>"


@pytest.mark.parametrize(
    "bodies,expected_500,expected_5xx",
    [
        pytest.param(_SPRING_BOOT_TIMESTAMPS, 1, 1, id="timestamp_collapses"),
        pytest.param(
            [_HTML_BODY, _HTML_BODY, "oops totally different"],
            2,
            2,
            id="non_json_failover_two_buckets",
        ),
    ],
)
def test_fault_analyzer_train_ticket_bucketing(bodies, expected_500, expected_5xx):
    """Real-world train-ticket bodies bucket correctly across JSON and non-JSON paths.

    `timestamp_collapses` proves Spring Boot bodies differing only in the timestamp
    field merge to one bucket. `non_json_failover_two_buckets` proves HTML bodies
    bucket via the default split() path without crashing.
    """
    analyzer = FaultAnalyzer("ts-basic-service")
    for body in bodies:
        analyzer.add_entry(_entry(500, body))

    assert analyzer.get_unique_faults_5xx() == expected_500
    assert analyzer.get_unique_faults_5xx() == expected_5xx


def test_fault_analyzer_train_ticket_distinct_messages_separate():
    """Different `message` values must produce separate buckets - guards against over-merging."""
    analyzer = FaultAnalyzer("ts-basic-service")
    body_a = (
        '{"timestamp":"2026-05-18T15:15:13.415+00:00","status":500,'
        '"error":"Internal Server Error","message":"NullPointerException at TravelService.find",'
        '"path":"/api/v1/basicservice/basic/travel"}'
    )
    body_b = (
        '{"timestamp":"2026-05-18T15:15:14.213+00:00","status":500,'
        '"error":"Internal Server Error","message":"Database connection refused",'
        '"path":"/api/v1/basicservice/basic/travel"}'
    )
    analyzer.add_entry(_entry(500, body_a))
    analyzer.add_entry(_entry(500, body_b))

    assert analyzer.get_unique_faults_5xx() == 2
    assert analyzer.get_unique_faults_5xx() == 2
