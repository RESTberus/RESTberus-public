"""Generic JSON-error normalization for services without a specific rule.

Services like restcountries/scs/ncs have no body-preprocessing branch, so their
minified Spring error bodies used to fragment fault buckets (per-request timestamp +
per-endpoint path glued into ~3 coarse tokens defeated Jaccard). The generic branch
drops the volatile timestamp and re-serializes the JSON so Jaccard can measure
similarity with the path retained. The per-request ``requestId`` correlation id is
dropped as well, so per-request copies of the same error collapse into one bucket.
"""

from restberus.server.telemetry.faults import FaultAnalyzer
from tests.server.telemetry.faults._helpers import _entry


def _spring(path: str, ts: str, message: str = "", request_id: str = "") -> str:
    request_field = f'"requestId":"{request_id}",' if request_id else ""
    return (
        f'{{"timestamp":"{ts}",{request_field}"status":500,'
        f'"error":"Internal Server Error",'
        f'"message":"{message}","path":"{path}"}}'
    )


_ENDPOINTS = [
    "/rest/v1/alpha/;SU9%s",
    "/rest/v1/currency/;SU9%s",
    "/rest/v1/name/;SU9%s",
    "/rest/v1/capital/;SU9%s",
    "/rest/v2/demonym/;SU9%s",
]
_GENERIC = '{"status":500,"message":"Internal Server Error"}'


def test_same_defect_across_endpoints_merges_to_one():
    """The %s defect on N distinct endpoints (differing only in path) → 1 bucket."""
    analyzer = FaultAnalyzer("restcountries")
    for i, path in enumerate(_ENDPOINTS):
        analyzer.add_entry(_entry(500, _spring(path, ts=f"2026-05-25T03:5{i}:30.513+00:00")))
    assert analyzer.get_unique_faults_5xx() == 1


def test_generic_500_stays_distinct_from_framework_error():
    """The generic app 500 and a specific Spring framework error message are different signatures."""
    analyzer = FaultAnalyzer("restcountries")
    analyzer.add_entry(_entry(500, _GENERIC))
    analyzer.add_entry(
        _entry(
            500,
            _spring(
                _ENDPOINTS[0],
                ts="2026-05-25T03:53:30.513+00:00",
                message="IndexOutOfBoundsException",
            ),
        )
    )
    assert analyzer.get_unique_faults_5xx() == 2


def test_timestamp_only_difference_merges():
    """Two identical bodies differing only by timestamp collapse to one bucket."""
    analyzer = FaultAnalyzer("restcountries")
    analyzer.add_entry(_entry(500, _spring("/rest/v1/alpha/x", ts="2026-05-25T03:53:30.513+00:00")))
    analyzer.add_entry(_entry(500, _spring("/rest/v1/alpha/x", ts="2026-05-25T09:11:02.998+00:00")))
    assert analyzer.get_unique_faults_5xx() == 1


def test_request_id_only_difference_merges():
    """Two identical bodies differing only by requestId collapse to one bucket."""
    analyzer = FaultAnalyzer("restcountries")
    analyzer.add_entry(
        _entry(500, _spring("/x", ts="2026-05-25T03:53:30.5+00:00", request_id="3771c824-167"))
    )
    analyzer.add_entry(
        _entry(500, _spring("/x", ts="2026-05-25T03:53:30.5+00:00", request_id="0c3d3b09-305"))
    )
    assert analyzer.get_unique_faults_5xx() == 1


def test_request_id_and_path_variants_merge():
    """Per-request copies of one error across N fuzzed paths collapse to one bucket.

    Fuzzing an endpoint with many path values yields bodies differing only by the
    embedded path and the requestId; once the requestId is dropped the remaining
    single-token path difference stays above the 0.7 threshold (7/9 = 0.78).
    """
    analyzer = FaultAnalyzer("petclinic-microservices")
    for i, owner_id in enumerate(["0", "-74748", "-540", "4285871", "2090", "A"]):
        body = (
            f'{{"timestamp":"2026-09-02T11:46:5{i}.014Z",'
            f'"path":"/api/gateway/owners/{owner_id}","status":500,'
            f'"error":"Internal Server Error","requestId":"{owner_id}-{i}"}}'
        )
        analyzer.add_entry(_entry(500, body, service_name="api-gateway"))
    assert analyzer.get_unique_faults_5xx() == 1


def test_distinct_messages_stay_separate():
    """Same shape/endpoint but genuinely different messages → separate buckets."""
    analyzer = FaultAnalyzer("restcountries")
    analyzer.add_entry(
        _entry(
            500,
            _spring("/x", ts="2026-05-25T03:53:30.5+00:00", message="NullPointerException at Foo"),
        )
    )
    analyzer.add_entry(
        _entry(
            500,
            _spring("/x", ts="2026-05-25T03:53:31.5+00:00", message="Database connection refused"),
        )
    )
    assert analyzer.get_unique_faults_5xx() == 2


def test_non_json_body_left_raw():
    """Non-JSON bodies pass through unchanged and bucket via the default split path."""
    analyzer = FaultAnalyzer("ncs")
    analyzer.add_entry(_entry(500, "boom"))
    analyzer.add_entry(_entry(500, "boom"))
    analyzer.add_entry(_entry(500, "an entirely unrelated crash trace"))
    assert analyzer.get_unique_faults_5xx() == 2
