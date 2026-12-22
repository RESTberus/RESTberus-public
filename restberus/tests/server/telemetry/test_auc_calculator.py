from pytest import approx

from restberus.common.models.experiment_report import RunAUCMetrics
from restberus.server.telemetry.auc_calculator import (
    calculate_auc,
    calculate_normalized_auc,
)
from tests._fixtures.factories import make_aggregated_metrics


def _two_sample_run():
    """The canonical two-sample run used across simple/raw assertions.

    Cumulative unique 5xx faults across samples: [2, 3]. Same shape used by both
    the raw-areas and normalized-AUC assertions; per-run final values diverge
    only via the second sample's deltas (8/16 traffic, etc.).
    """
    return [
        make_aggregated_metrics(unique_faults_5xx=2, downstream_unique_faults_5xx=1),
        make_aggregated_metrics(
            total_requests=200,
            requests_2xx=160,
            requests_4xx=20,
            requests_5xx=20,
            requests_400=10,
            requests_500=10,
            operation_coverage_count=8,
            operation_coverage_percentage=80.0,
            unique_faults_5xx=3,
            downstream_unique_faults_5xx=2,
        ),
    ]


def test_calculate_auc_raw_and_normalized():
    """One canonical two-sample run; verify both raw areas and self-normalized AUC."""
    samples = _two_sample_run()

    # Raw areas: trapezoid sums of cumulative counts
    areas = calculate_auc(samples)
    assert areas.area_2xx == 160.0  # _trap_sum([80, 160]) = 80 + 80
    assert areas.area_4xx == 20.0
    assert areas.area_5xx == 20.0
    assert areas.area_400 == 10.0
    assert areas.area_500 == 10.0
    assert areas.area_unique_5xx == 3.5  # _trap_sum([2, 3]) = 2 + 1.5
    assert areas.area_downstream_unique_5xx == 2.0  # _trap_sum([1, 2]) = 1 + 1
    assert areas.area_branch_coverage == approx(0.75)  # 0.5 + 0.25
    assert areas.area_line_coverage == approx(0.9)  # 0.6 + 0.3
    assert areas.area_method_coverage == approx(1.05)  # 0.7 + 0.35
    # Coverage uses per-run rate averaging: (0.5 + 0.4) / 2 = 0.45
    assert areas.area_covered_operations == approx(0.45)

    # Normalized with own raw areas as max → cross-run metrics all 1.0
    # (except those with zero raw values which fall back to 0.0)
    auc_norm = calculate_normalized_auc(samples, max_values=areas)
    assert auc_norm.area_2xx == approx(1.0)
    assert auc_norm.area_4xx == approx(1.0)
    assert auc_norm.area_5xx == approx(1.0)
    assert auc_norm.area_400 == approx(1.0)
    assert auc_norm.area_500 == approx(1.0)
    assert auc_norm.area_unique_5xx == approx(1.0)
    assert auc_norm.area_downstream_unique_5xx == approx(1.0)
    assert auc_norm.area_branch_coverage == approx(1.0)
    assert auc_norm.area_line_coverage == approx(1.0)
    assert auc_norm.area_method_coverage == approx(1.0)
    # Zero raw values guard returns 0.0
    assert auc_norm.area_401 == approx(0.0)
    assert auc_norm.area_403 == approx(0.0)
    assert auc_norm.area_404 == approx(0.0)
    assert auc_norm.area_503 == approx(0.0)
    assert auc_norm.area_504 == approx(0.0)
    # Covered operations uses per-run rate averaging (unchanged by normalization)
    assert auc_norm.area_covered_operations == approx(0.45)


def test_cross_run_max_normalization():
    """Verify that cross-run max normalization produces comparable scores across runs.

    Run A: cumulative unique 5xx faults [1, 3]   → area = 2.5
    Run B: cumulative unique 5xx faults [4, 12]  → area = 10.0
    Cross-run max = 10.0 → Run A normalized = 0.25, Run B = 1.0.
    """
    # Run A: 1 then 3 unique 5xx faults
    run_a = [
        make_aggregated_metrics(unique_faults_5xx=1),
        make_aggregated_metrics(
            total_requests=200,
            requests_2xx=160,
            requests_4xx=20,
            requests_5xx=20,
            requests_400=10,
            requests_500=10,
            operation_coverage_count=8,
            operation_coverage_percentage=80.0,
            unique_faults_5xx=3,
        ),
    ]
    # Run B: 4 then 12 unique 5xx faults
    run_b = [
        make_aggregated_metrics(unique_faults_5xx=4),
        make_aggregated_metrics(
            total_requests=200,
            requests_2xx=160,
            requests_4xx=20,
            requests_5xx=20,
            requests_400=10,
            requests_500=10,
            operation_coverage_count=8,
            operation_coverage_percentage=80.0,
            unique_faults_5xx=12,
        ),
    ]

    run_a_areas = calculate_auc(run_a).model_dump()
    run_b_areas = calculate_auc(run_b).model_dump()

    # Cross-run max for unique 5xx: max(2.5, 10.0) = 10.0
    assert run_a_areas["area_unique_5xx"] == approx(2.5)
    assert run_b_areas["area_unique_5xx"] == approx(10.0)

    max_values = RunAUCMetrics(**{k: max(run_a_areas[k], run_b_areas[k]) for k in run_a_areas})

    auc_a = calculate_normalized_auc(run_a, max_values=max_values)
    auc_b = calculate_normalized_auc(run_b, max_values=max_values)

    # Run A normalized: 2.5 / 10.0 = 0.25; Run B: 10.0 / 10.0 = 1.0
    assert auc_a.area_unique_5xx == approx(0.25)
    assert auc_b.area_unique_5xx == approx(1.0)
    # Both runs have identical HTTP traffic → both normalize to 1.0
    assert auc_a.area_2xx == approx(1.0)
    assert auc_b.area_2xx == approx(1.0)
