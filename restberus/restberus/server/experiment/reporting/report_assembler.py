"""Report assembly: validate runs, compute AUC, build RunSummary and ExperimentReport."""

import asyncio
import logging
from typing import Any

from restberus.common.models.enums import RunStatus
from restberus.common.models.experiment_report import (
    ExperimentReport,
    RunAUCMetrics,
    RunCodeCoverage,
    RunInteractions,
    RunOperationCoverage,
    RunSummary,
)
from restberus.server.errors import ExperimentNotFoundError, ExperimentReportError
from restberus.server.experiment.experiment import Experiment
from restberus.server.run.run import Run
from restberus.server.telemetry.auc_calculator import (
    calculate_auc,
    calculate_normalized_auc,
)
from restberus.server.telemetry.telemetry import AggregatedMetrics

from ..validation import check_runs_validity
from .run_aggregator import RunAggregator

__all__ = [
    "ReportAssembler",
]

logger = logging.getLogger(__name__)


class ReportAssembler:
    """Validates runs, computes AUC, and assembles ``ExperimentReport`` from aggregated telemetry."""

    def __init__(
        self,
        experiment_run_repo: Any,
        telemetry_repo: Any,
        aggregator: RunAggregator,
        settings: Any,
    ) -> None:
        self._experiment_run_repo = experiment_run_repo
        self._telemetry_repo = telemetry_repo
        self._aggregator = aggregator
        self._settings = settings

    async def build_report(
        self, experiment_id: str, normalize_auc_values: bool
    ) -> ExperimentReport:
        """Generate a full experiment report from aggregated telemetry snapshots."""
        exp = await self._experiment_run_repo.get_experiment(experiment_id)
        if not exp:
            raise ExperimentNotFoundError(f"Experiment {experiment_id} not found")

        total_runs = await self._experiment_run_repo.count_runs_for_experiment(experiment_id)
        if total_runs == 0 or total_runs is None:
            raise ExperimentReportError(f"No runs found for experiment {experiment_id}")

        runs = await self._get_valid_runs(exp)
        total_valid_runs = len(runs)
        if total_valid_runs == 0:
            raise ExperimentReportError(f"No valid runs found for experiment {experiment_id}")

        precomputed_samples: dict[str, list[AggregatedMetrics]] = {}
        for run in runs:
            precomputed_samples[run.id] = await self._aggregator.fetch_and_aggregate(
                run, exp.config.interaction_budget
            )

        api_max_values = await self._compute_api_max_values(
            runs, normalize_auc_values, precomputed_samples
        )

        tasks = []
        for run in runs:
            tasks.append(
                self._generate_run_summary(
                    run,
                    normalize_auc_values,
                    api_max_values,
                    samples=precomputed_samples[run.id],
                )
            )

        run_summaries = await asyncio.gather(*tasks)
        valid_run_summaries = [s for s in run_summaries if s is not None]

        return ExperimentReport(
            id=experiment_id,
            name=exp.name,
            status=exp.status,
            total_runs=total_runs,
            total_valid_runs=len(valid_run_summaries),
            runs=valid_run_summaries,
        )

    async def _get_valid_runs(self, experiment: Experiment) -> list[Run]:
        validity = await check_runs_validity(experiment.runs, self._telemetry_repo)
        return [
            run
            for run in experiment.runs
            if run.status == RunStatus.COMPLETED and validity.get(run.id, False)
        ]

    async def _generate_run_summary(
        self,
        run: Run,
        normalize_auc_values: bool,
        api_max_values: dict[str, RunAUCMetrics],
        samples: list[AggregatedMetrics] | None = None,
    ) -> RunSummary | None:
        if samples is None:
            samples = await self._aggregator.fetch_and_aggregate(
                run, self._settings.default_interaction_budget
            )

        if normalize_auc_values:
            max_values = api_max_values[str(run.api_id)]
            auc_metrics = calculate_normalized_auc(samples, max_values)
        else:
            auc_metrics = calculate_auc(samples)

        try:
            return self._create_run_summary(run=run, samples=samples, auc_metrics=auc_metrics)
        except ValueError:
            logger.warning("Run %s has no aggregated metrics, skipping", run.id)
            return None

    @staticmethod
    def _create_run_summary(
        run: Run,
        samples: list[AggregatedMetrics],
        auc_metrics: RunAUCMetrics,
    ) -> RunSummary:
        if not samples:
            raise ValueError(f"No aggregated metrics found for run {run.id}")

        final_m = samples[-1]

        return RunSummary(
            id=run.id,
            experiment_id=run.experiment_id,
            tool_name=run.tool_name,
            api_id=run.api_id,
            repetition=run.repetition,
            status=run.status,
            interactions=RunInteractions(
                count=final_m.total_requests,
                requests_2xx=final_m.requests_2xx,
                requests_4xx=final_m.requests_4xx,
                requests_5xx=final_m.requests_5xx,
                requests_400=final_m.requests_400,
                requests_401=final_m.requests_401,
                requests_403=final_m.requests_403,
                requests_404=final_m.requests_404,
                requests_500=final_m.requests_500,
                requests_503=final_m.requests_503,
                requests_504=final_m.requests_504,
            ),
            coverage=RunOperationCoverage(
                operation_coverage_count=final_m.operation_coverage_count,
                operation_coverage_percentage=final_m.operation_coverage_percentage,
                total_operations=final_m.total_operations,
            ),
            unique_faults_5xx=final_m.unique_faults_5xx,
            downstream_unique_faults_5xx=final_m.downstream_unique_faults_5xx,
            target_unique_faults_5xx=final_m.target_unique_faults_5xx,
            hidden_unique_faults_5xx=final_m.hidden_unique_faults_5xx,
            code_coverage=RunCodeCoverage(
                branch_coverage=final_m.code_coverage.branch_coverage,
                line_coverage=final_m.code_coverage.line_coverage,
                method_coverage=final_m.code_coverage.method_coverage,
            ),
            total_requests=final_m.total_requests,
            auc_metrics=auc_metrics,
        )

    async def _compute_api_max_values(
        self,
        runs: list[Run],
        normalize_auc_values: bool,
        precomputed_samples: dict[str, list[AggregatedMetrics]],
    ) -> dict[str, RunAUCMetrics]:
        if not normalize_auc_values:
            return {}

        api_runs: dict[str, list[Run]] = {}
        for run in runs:
            api_runs.setdefault(str(run.api_id), []).append(run)

        api_max_values: dict[str, RunAUCMetrics] = {}
        for api_id, runs_in_api in api_runs.items():
            metric_maxs: dict[str, float] = {}
            for run in runs_in_api:
                samples = precomputed_samples[run.id]
                raw_areas = calculate_auc(samples)
                for metric, value in raw_areas.model_dump().items():
                    if metric not in metric_maxs or value > metric_maxs[metric]:
                        metric_maxs[metric] = value
            api_max_values[api_id] = RunAUCMetrics(**metric_maxs)

        return api_max_values
