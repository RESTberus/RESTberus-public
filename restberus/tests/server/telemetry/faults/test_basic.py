import pytest

from restberus.server.telemetry.faults import FaultAnalyzer
from tests.server.telemetry.faults._helpers import _entry


def test_fault_analyzer():
    """Bucket counts grow correctly across same-bucket and new-bucket inserts."""
    analyzer = FaultAnalyzer("test-api")

    # 5xx Error 1
    analyzer.add_entry(_entry(500, "Internal server error"))
    assert analyzer.get_unique_faults_5xx() == 1

    # Similar 5xx Error 1 (high similarity)
    analyzer.add_entry(_entry(500, "Internal server error occurred"))
    assert analyzer.get_unique_faults_5xx() == 1

    # Different 5xx Error 2 (not 500)
    analyzer.add_entry(_entry(503, "Service Unavailable"))
    assert analyzer.get_unique_faults_5xx() == 2

    # Different 500 Error 3
    analyzer.add_entry(_entry(500, "Database connection failed"))
    assert analyzer.get_unique_faults_5xx() == 3


@pytest.mark.parametrize(
    ("api_name", "threshold", "expected_5xx"),
    [
        pytest.param("test-api", 0.7, 1, id="0.714>=0.7-merged"),
        pytest.param("features-service", 0.8, 2, id="0.714<0.8-distinct"),
    ],
)
def test_fault_analyzer_restgym_parity_per_api_threshold(api_name, threshold, expected_5xx):
    """Constructor threshold controls bucketing strictness per restgym's per-API map.

    Bodies with intersection=5, union=7 → Jaccard ≈ 0.714.
    """
    body1 = "a b c d e"
    body2 = "a b c d e f g"

    analyzer = FaultAnalyzer(api_name, threshold=threshold)
    analyzer.add_entry(_entry(500, body1))
    analyzer.add_entry(_entry(500, body2))
    assert analyzer.get_unique_faults_5xx() == expected_5xx
