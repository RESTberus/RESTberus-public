"""Read-time normalization (normalize_auc_from_raw) must match calculate_normalized_auc.

The refactor moves AUC normalization out of generation and into read time: stored AUC is
raw, and normalization becomes raw_area / cross-run-max. These tests pin that the new
read-time path produces the same numbers as the original sample-based normalization.
"""

from pytest import approx

from restberus.common.models.experiment_report import RunAUCMetrics
from restberus.server.telemetry.auc_calculator import (
    calculate_auc,
    calculate_normalized_auc,
    max_auc_metrics,
    normalize_auc_from_raw,
)
from tests._fixtures.factories import make_aggregated_metrics, make_run_auc_metrics


def _run_a_samples():
    return [
        make_aggregated_metrics(total_requests=50, requests_2xx=40, requests_5xx=2),
        make_aggregated_metrics(total_requests=100, requests_2xx=80, requests_5xx=5),
    ]


def _run_b_samples():
    return [
        make_aggregated_metrics(total_requests=30, requests_2xx=20, requests_5xx=1),
        make_aggregated_metrics(total_requests=120, requests_2xx=110, requests_5xx=8),
    ]


def _assert_auc_equal(a: RunAUCMetrics, b: RunAUCMetrics) -> None:
    da, db = a.model_dump(), b.model_dump()
    for field in da:
        assert da[field] == approx(db[field]), field


def test_normalize_from_raw_matches_sample_based():
    samples_a, samples_b = _run_a_samples(), _run_b_samples()

    raw_a = calculate_auc(samples_a)
    raw_b = calculate_auc(samples_b)
    max_values = max_auc_metrics([raw_a, raw_b])

    # Old path: normalize directly from samples. New path: divide stored raw by max.
    _assert_auc_equal(
        calculate_normalized_auc(samples_a, max_values),
        normalize_auc_from_raw(raw_a, max_values),
    )
    _assert_auc_equal(
        calculate_normalized_auc(samples_b, max_values),
        normalize_auc_from_raw(raw_b, max_values),
    )


def test_max_auc_metrics_is_field_wise_max():
    m = max_auc_metrics(
        [
            make_run_auc_metrics(area_2xx=1.0, area_5xx=9.0),
            make_run_auc_metrics(area_2xx=4.0, area_5xx=2.0),
        ]
    )
    assert m.area_2xx == 4.0
    assert m.area_5xx == 9.0


def test_normalize_divide_by_zero_is_zero():
    raw = make_run_auc_metrics(area_2xx=3.0)
    zero_max = make_run_auc_metrics()  # all zeros
    normalized = normalize_auc_from_raw(raw, zero_max)
    assert normalized.area_2xx == 0.0


def test_area_covered_operations_is_not_cross_run_normalized():
    raw = make_run_auc_metrics(area_covered_operations=0.42, area_2xx=2.0)
    max_values = make_run_auc_metrics(area_covered_operations=10.0, area_2xx=4.0)
    normalized = normalize_auc_from_raw(raw, max_values)
    # carried over as-is, matching calculate_normalized_auc's per-run averaging scheme
    assert normalized.area_covered_operations == 0.42
    assert normalized.area_2xx == approx(0.5)
