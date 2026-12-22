from collections import defaultdict
from typing import Any, Final

from restberus.server.run.run import Run
from restberus.server.telemetry.faults import FaultAnalyzer, FaultDedupAlgorithm
from restberus.server.telemetry.oas_coverage_analyzer import (
    OASCoverageAnalyzer,
)
from restberus.server.telemetry.operation_matcher import OperationMatcher
from restberus.server.telemetry.telemetry import (
    AggregatedMetrics,
    CodeCoveragePercentage,
    CodeCoverageSample,
    TrafficEntry,
)

__all__ = [
    "RunAggregator",
]

HTTP_STATUS_CLASSES: Final[dict[int, str]] = {2: "2xx", 4: "4xx", 5: "5xx"}
HTTP_STATUS_SPECIFIC: Final[set[int]] = {400, 401, 403, 404, 500, 503, 504}

STATUS_COUNT_KEYS: Final[list[str]] = [
    *(HTTP_STATUS_CLASSES[c] for c in sorted(HTTP_STATUS_CLASSES)),
    *(str(c) for c in sorted(HTTP_STATUS_SPECIFIC)),
]


def default_status_counts() -> dict[str, int]:
    return dict.fromkeys(STATUS_COUNT_KEYS, 0)


def aggregate_samples_by_cycle(
    samples: list[CodeCoverageSample],
) -> list[CodeCoverageSample]:
    """Group per-service samples by timestamp and sum raw counters per cycle."""
    if not samples:
        return []

    by_ts: dict[float, list[CodeCoverageSample]] = defaultdict(list)
    for s in samples:
        by_ts[s.timestamp].append(s)

    aggregated: list[CodeCoverageSample] = []
    for ts in sorted(by_ts):
        group = by_ts[ts]
        aggregated.append(
            CodeCoverageSample(
                covered_branches=sum(s.covered_branches for s in group),
                missed_branches=sum(s.missed_branches for s in group),
                covered_lines=sum(s.covered_lines for s in group),
                missed_lines=sum(s.missed_lines for s in group),
                covered_methods=sum(s.covered_methods for s in group),
                missed_methods=sum(s.missed_methods for s in group),
                timestamp=ts,
                service_name="__aggregated__",
            )
        )
    return aggregated


class RunAggregator:
    """Fetches run telemetry and produces cumulative ``AggregatedMetrics`` snapshots.

    Iterates traffic in batches (of configurable ``step`` size), tracking
    cumulative status-code counts, OAS coverage, unique faults, and code coverage.
    """

    def __init__(
        self,
        telemetry_repo: Any,
        api_manager: Any,
        sample_step: int,
        default_jaccard_threshold: float,
        detect_hidden_faults: bool = True,
        dedup_algorithm: FaultDedupAlgorithm = FaultDedupAlgorithm.HYBRID,
    ) -> None:
        self._telemetry_repo = telemetry_repo
        self._api_manager = api_manager
        self._sample_step = sample_step
        self._default_jaccard_threshold = default_jaccard_threshold
        self._detect_hidden_faults = detect_hidden_faults
        self._dedup_algorithm = dedup_algorithm

    async def fetch_and_aggregate(
        self,
        run: Run,
        limit_interactions: int,
    ) -> list[AggregatedMetrics]:
        """Load telemetry for a run and produce aggregated metric snapshots."""
        traffic = await self._telemetry_repo.get_traffic_entries_for_run(
            run.id, head=limit_interactions
        )
        coverage = await self._telemetry_repo.get_coverage_samples_for_run(run.id)
        traces = await self._telemetry_repo.get_trace_spans_for_run(run.id)

        traces_map: dict[str, list[Any]] = {}
        for span in traces:
            traces_map.setdefault(span.request_id, []).append(span)

        service_matchers = await self._api_manager.get_service_matchers(run.system_name)
        return self.aggregate(run, service_matchers, traffic, coverage, traces_map)

    def aggregate(
        self,
        run: Run,
        service_matchers: dict[str, OperationMatcher],
        traffic: list[TrafficEntry],
        coverage_samples: list[CodeCoverageSample],
        traces_map: dict[str, list[Any]] | None = None,
    ) -> list[AggregatedMetrics]:
        """Iterate through traffic in batches and generate cumulative metrics snapshots."""
        cycle_samples = aggregate_samples_by_cycle(coverage_samples)

        target_service = run.deployment_config.api.service_name
        oas_coverage_analyzer = OASCoverageAnalyzer(service_matchers, target_service)

        fault_analyzer = FaultAnalyzer(
            target_service,
            threshold=self._resolve_fault_threshold(run),
            operation_matchers=service_matchers,
            detect_hidden_faults=self._detect_hidden_faults,
            algorithm=self._dedup_algorithm,
        )

        aggregated_samples: list[AggregatedMetrics] = []
        status_counts = default_status_counts()
        step = self._sample_step

        for current_limit in range(step, len(traffic) + 1, step):
            start_idx = current_limit - step
            for j in range(start_idx, current_limit):
                entry = traffic[j]
                spans = traces_map.get(entry.request_id) if traces_map is not None else None
                oas_coverage_analyzer.add_entry(entry)
                if spans:
                    oas_coverage_analyzer.add_trace(spans, entry.request_id)
                fault_analyzer.add_entry(entry, spans)

            self._calculate_status_counts(
                traffic, offset=start_idx, limit=current_limit, counts=status_counts
            )

            covered_count, coverage_pct, total_ops = oas_coverage_analyzer.get_coverage()

            last_ts = traffic[current_limit - 1].timestamp or 0
            code_coverage = self._find_closest_code_coverage(last_ts, cycle_samples)

            aggregated_samples.append(
                self._create_aggregated_metrics_snapshot(
                    total_requests=current_limit,
                    status_counts=status_counts,
                    covered_count=covered_count,
                    coverage_pct=coverage_pct,
                    total_ops=total_ops,
                    fault_analyzer=fault_analyzer,
                    code_coverage=code_coverage,
                )
            )
        return aggregated_samples

    @staticmethod
    def _create_aggregated_metrics_snapshot(
        total_requests: int,
        status_counts: dict[str, int],
        covered_count: int,
        coverage_pct: float,
        total_ops: int,
        fault_analyzer: FaultAnalyzer,
        code_coverage: CodeCoveragePercentage,
    ) -> AggregatedMetrics:
        return AggregatedMetrics(
            total_requests=total_requests,
            requests_2xx=status_counts["2xx"],
            requests_4xx=status_counts["4xx"],
            requests_5xx=status_counts["5xx"],
            requests_400=status_counts["400"],
            requests_401=status_counts["401"],
            requests_403=status_counts["403"],
            requests_404=status_counts["404"],
            requests_500=status_counts["500"],
            requests_503=status_counts["503"],
            requests_504=status_counts["504"],
            operation_coverage_count=covered_count,
            operation_coverage_percentage=coverage_pct,
            total_operations=total_ops,
            unique_faults_5xx=fault_analyzer.get_unique_faults_5xx(),
            downstream_unique_faults_5xx=fault_analyzer.get_downstream_unique_faults_5xx(),
            target_unique_faults_5xx=fault_analyzer.get_target_unique_faults_5xx(),
            hidden_unique_faults_5xx=fault_analyzer.get_hidden_unique_faults_5xx(),
            code_coverage=code_coverage,
        )

    @staticmethod
    def _calculate_status_counts(
        traffic: list, offset: int, limit: int, counts: dict[str, int]
    ) -> None:
        for i in range(offset, min(limit, len(traffic))):
            status = traffic[i].status
            cls_key = HTTP_STATUS_CLASSES.get(status // 100)
            if cls_key:
                counts[cls_key] += 1
                if status in HTTP_STATUS_SPECIFIC:
                    counts[str(status)] += 1

    def _find_closest_code_coverage(
        self, last_ts: float, cycle_samples: list[CodeCoverageSample]
    ) -> CodeCoveragePercentage:
        if not cycle_samples:
            return CodeCoveragePercentage(
                branch_coverage=0.0, line_coverage=0.0, method_coverage=0.0
            )
        closest_cov = min(cycle_samples, key=lambda s: abs(s.timestamp - last_ts))
        return CodeCoveragePercentage.from_sample(closest_cov)

    def _resolve_fault_threshold(self, run: Run) -> float:
        if run.deployment_config.jaccard is not None:
            return run.deployment_config.jaccard.similarity
        return self._default_jaccard_threshold
