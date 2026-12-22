"""Calculates Area Under Curve (AUC) metrics from cumulative telemetry samples."""

from restberus.common.models.experiment_report import RunAUCMetrics
from restberus.server.telemetry.telemetry import AggregatedMetrics

__all__ = [
    "calculate_normalized_auc",
    "calculate_auc",
    "max_auc_metrics",
    "normalize_auc_from_raw",
]

# Metrics that are cross-run normalized (raw_area / cross-run-max). All AUC fields
# except area_covered_operations, which uses per-run averaging and is left unchanged.
_NORMALIZABLE_AUC_FIELDS: tuple[str, ...] = (
    "area_2xx",
    "area_4xx",
    "area_5xx",
    "area_400",
    "area_401",
    "area_403",
    "area_404",
    "area_500",
    "area_503",
    "area_504",
    "area_unique_5xx",
    "area_downstream_unique_5xx",
    "area_target_unique_5xx",
    "area_branch_coverage",
    "area_line_coverage",
    "area_method_coverage",
)


def max_auc_metrics(raws: list[RunAUCMetrics]) -> RunAUCMetrics:
    """Field-wise maximum across a group of raw AUC metrics.

    Mirrors the cross-run maxima previously derived in
    ``ExperimentReporter._compute_api_max_values`` but operates directly on stored
    raw AUC values instead of re-aggregating telemetry samples.
    """
    if not raws:
        raise ValueError("Cannot compute max of an empty AUC metrics list")

    dumps = [r.model_dump() for r in raws]
    return RunAUCMetrics(**{field: max(d[field] for d in dumps) for field in dumps[0]})


def normalize_auc_from_raw(
    raw: RunAUCMetrics,
    max_values: RunAUCMetrics,
) -> RunAUCMetrics:
    """Normalize a run's raw AUC to [0, 1] using cross-run maxima.

    Each normalizable metric becomes ``raw_area / max_area`` (0.0 when the max is 0).
    ``area_covered_operations`` is not cross-run normalized and is carried over as-is,
    matching the scheme in :func:`calculate_normalized_auc`.
    """
    values = raw.model_dump()
    maxes = max_values.model_dump()
    for field in _NORMALIZABLE_AUC_FIELDS:
        max_value = maxes[field]
        values[field] = values[field] / max_value if max_value else 0.0
    return RunAUCMetrics(**values)


def calculate_auc(samples: list[AggregatedMetrics]) -> RunAUCMetrics:
    """Compute raw trap_sum for all AUC metrics.

    Returns a RunAUCMetrics carrying raw trap_sum values for every metric that
    may be normalized, including area_covered_operations (which uses a different
    normalization scheme and is not cross-run normalized).
    """
    n = len(samples)

    return RunAUCMetrics(
        area_2xx=_trap_sum([float(s.requests_2xx) for s in samples]),
        area_4xx=_trap_sum([float(s.requests_4xx) for s in samples]),
        area_5xx=_trap_sum([float(s.requests_5xx) for s in samples]),
        area_400=_trap_sum([float(s.requests_400) for s in samples]),
        area_401=_trap_sum([float(s.requests_401) for s in samples]),
        area_403=_trap_sum([float(s.requests_403) for s in samples]),
        area_404=_trap_sum([float(s.requests_404) for s in samples]),
        area_500=_trap_sum([float(s.requests_500) for s in samples]),
        area_503=_trap_sum([float(s.requests_503) for s in samples]),
        area_504=_trap_sum([float(s.requests_504) for s in samples]),
        area_branch_coverage=_trap_sum([s.code_coverage.branch_coverage or 0.0 for s in samples]),
        area_line_coverage=_trap_sum([s.code_coverage.line_coverage or 0.0 for s in samples]),
        area_method_coverage=_trap_sum([s.code_coverage.method_coverage or 0.0 for s in samples]),
        area_unique_5xx=_trap_sum([float(s.unique_faults_5xx) for s in samples]),
        area_downstream_unique_5xx=_trap_sum(
            [float(s.downstream_unique_faults_5xx) for s in samples]
        ),
        area_target_unique_5xx=_trap_sum([float(s.target_unique_faults_5xx) for s in samples]),
        area_covered_operations=(
            _trap_sum([s.operation_coverage_percentage / 100.0 for s in samples]) / n if n else 0.0
        ),
    )


def calculate_normalized_auc(
    samples: list[AggregatedMetrics],
    max_values: RunAUCMetrics,
) -> RunAUCMetrics:
    """Calculate AUC metrics normalized to [0, 1] using cross-run maximums.

    Each metric's raw area is divided by the maximum raw area observed across
    all runs for the same API. This ensures scores are comparable across runs
    regardless of sample count or total request volume.

    area_covered_operations is not cross-run normalized - it uses per-run
    averaging (rate / 100, divided by n).
    """
    return normalize_auc_from_raw(calculate_auc(samples), max_values)


def _trap_sum(values: list[float]) -> float:
    """Trapezoidal sum assuming y0=0 at t=0 and dt=1."""
    if not values:
        return 0.0
    # Equivalent to sum of areas of trapezoids: (y0+y1)/2 + (y1+y2)/2 + ...
    # Since y0=0, this simplifies to y1 + y2 + ... + y_{n-1} + yn/2
    return sum(values[:-1]) + values[-1] / 2.0
