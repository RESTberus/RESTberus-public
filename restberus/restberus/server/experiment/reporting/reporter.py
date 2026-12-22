import asyncio
import logging
from typing import Final

from restberus.common.models.enums import ExperimentStatus, ReportStatus
from restberus.common.models.experiment_report import (
    ExperimentReport,
    RunSummary,
)
from restberus.server.errors import ExperimentNotFoundError, ExperimentReportError
from restberus.server.telemetry.auc_calculator import (
    max_auc_metrics,
    normalize_auc_from_raw,
)

from ..context import ExperimentContext
from .report_assembler import ReportAssembler
from .run_aggregator import RunAggregator

__all__ = [
    "ExperimentReporter",
]

logger = logging.getLogger(__name__)


class ExperimentReporter:
    """Generates experiment reports based on completed runs and collected telemetry."""

    def __init__(self, ctx: ExperimentContext):
        self.ctx = ctx
        self.settings = ctx.settings
        self.telemetry_repo = ctx.telemetry_repo
        self.api_manager = ctx.api_manager
        self.experiment_run_repo = ctx.experiment_run_repo
        self.report_repo = ctx.report_repo

        self._sample_step: Final = self.settings.sample_step
        self._default_jaccard_threshold: Final = self.settings.default_jaccard_threshold

        self.aggregator = RunAggregator(
            telemetry_repo=self.telemetry_repo,
            api_manager=self.api_manager,
            sample_step=self._sample_step,
            default_jaccard_threshold=self._default_jaccard_threshold,
            detect_hidden_faults=self.settings.downstream_fault_detection_enabled,
            dedup_algorithm=self.settings.fault_dedup_algorithm,
        )
        self.assembler = ReportAssembler(
            experiment_run_repo=self.experiment_run_repo,
            telemetry_repo=self.telemetry_repo,
            aggregator=self.aggregator,
            settings=self.settings,
        )

        self._active_report_tasks: dict[str, asyncio.Task[None]] = {}

    async def get_experiment_report(
        self, experiment_id: str, normalize_auc_values: bool
    ) -> ExperimentReport:
        """Generate a detailed report for an experiment with RESTgym metrics.

        Args:
            experiment_id: ID of the experiment to generate a report for.
            normalize_auc_values: If True, applies AUC normalization to the report metrics.

        Returns:
            An ExperimentReport containing per-run metrics and overall experiment info.
        """
        return await self.assembler.build_report(experiment_id, normalize_auc_values)

    async def request_experiment_report(
        self, experiment_id: str, force: bool = False
    ) -> ReportStatus:
        """Request background generation of an experiment's report.

        Args:
            experiment_id: ID of the experiment to generate a report for.
            force: If True, forces regeneration by deleting any existing report.

        Returns:
            ReportStatus indicating the current state of the report after the request.
        """
        if experiment_id in self._active_report_tasks:
            return ReportStatus.GENERATING

        existing = await self.report_repo.get_report_status(experiment_id)
        if existing is not None and not force:
            status, _, _ = existing
            if status != ReportStatus.FAILED:
                return status

        if force:
            await self.report_repo.delete_reports_for_experiments([experiment_id])

        await self.report_repo.upsert_report_status(experiment_id, ReportStatus.GENERATING)
        task = asyncio.create_task(self._run_report_generation(experiment_id))
        self._active_report_tasks[experiment_id] = task
        return ReportStatus.GENERATING

    async def _run_report_generation(self, experiment_id: str) -> None:
        try:
            report = await self.get_experiment_report(experiment_id, normalize_auc_values=False)
            await self.report_repo.save_run_summaries(experiment_id, report.runs)
            logger.info("Report generation completed")
        except (ExperimentNotFoundError, ExperimentReportError) as e:
            logger.info("Report generation failed: %s", e.message)
            await self.report_repo.upsert_report_status(
                experiment_id, ReportStatus.FAILED, error=e.message
            )
        except Exception as e:
            logger.exception("Report generation errored")
            await self.report_repo.upsert_report_status(
                experiment_id, ReportStatus.FAILED, error=str(e)
            )
        finally:
            self._active_report_tasks.pop(experiment_id, None)

    async def get_stored_report(
        self, experiment_id: str, normalize_auc_values: bool
    ) -> tuple[ReportStatus, str | None, ExperimentReport | None] | None:
        """Read a persisted report.

        Args:
            experiment_id: ID of the experiment to retrieve the report for.
            normalize_auc_values: If True, applies AUC normalization to the retrieved report.

        Returns:
            A tuple of (ReportStatus, error message if any, ExperimentReport if available), or None if no report exists.
        """
        status_info = await self.report_repo.get_report_status(experiment_id)
        if status_info is None:
            return None

        status, error, _ = status_info
        if status != ReportStatus.COMPLETED:
            return status, error, None

        summaries = await self.report_repo.get_run_summaries(experiment_id)
        if normalize_auc_values:
            summaries = self._normalize_summaries(summaries)

        exp = await self.experiment_run_repo.get_experiment(experiment_id)
        total_runs = await self.experiment_run_repo.count_runs_for_experiment(experiment_id)
        report = ExperimentReport(
            id=experiment_id,
            name=exp.name if exp else experiment_id,
            status=exp.status if exp else ExperimentStatus.COMPLETED,
            total_runs=total_runs or 0,
            total_valid_runs=len(summaries),
            runs=summaries,
        )
        return status, error, report

    @staticmethod
    def _normalize_summaries(summaries: list[RunSummary]) -> list[RunSummary]:
        """Apply cross-run AUC normalization to stored summaries."""
        by_api: dict[str, list[RunSummary]] = {}
        for s in summaries:
            by_api.setdefault(str(s.api_id), []).append(s)

        api_max = {
            api: max_auc_metrics([s.auc_metrics for s in group]) for api, group in by_api.items()
        }

        return [
            s.model_copy(
                update={
                    "auc_metrics": normalize_auc_from_raw(s.auc_metrics, api_max[str(s.api_id)])
                }
            )
            for s in summaries
        ]
