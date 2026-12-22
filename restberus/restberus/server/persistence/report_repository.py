"""Repository for persisted experiment reports.

Reports are stored as per-run summary rows (relational columns, no JSON blob) plus a
small parent row tracking generation status. Stored AUC is raw; normalization is applied
at read time, so a single generation serves both normalize variants.
"""

import logging
import time

import aiosqlite

from restberus.common.models.base import APIId
from restberus.common.models.enums import ReportStatus
from restberus.common.models.experiment_report import (
    RunAUCMetrics,
    RunCodeCoverage,
    RunInteractions,
    RunOperationCoverage,
    RunSummary,
)
from restberus.server.persistence.database import DatabaseManager

logger = logging.getLogger(__name__)

# Column order for report_run_summaries inserts. Built once and reused so the INSERT
# placeholders always line up with _summary_to_row().
_AUC_FIELDS: tuple[str, ...] = tuple(RunAUCMetrics.model_fields.keys())

_RUN_SUMMARY_COLUMNS: tuple[str, ...] = (
    "run_id",
    "experiment_id",
    "tool_name",
    "system_name",
    "chart_name",
    "repetition",
    "status",
    "interactions_count",
    "requests_2xx",
    "requests_4xx",
    "requests_5xx",
    "requests_400",
    "requests_401",
    "requests_403",
    "requests_404",
    "requests_500",
    "requests_503",
    "requests_504",
    "operation_coverage_count",
    "operation_coverage_percentage",
    "total_operations",
    "unique_faults_5xx",
    "downstream_unique_faults_5xx",
    "target_unique_faults_5xx",
    "hidden_unique_faults_5xx",
    "branch_coverage",
    "line_coverage",
    "method_coverage",
    "total_requests",
    *_AUC_FIELDS,
)


class ReportRepository:
    """Data access layer for generated experiment reports in the SQLite database."""

    def __init__(self, database_manager: DatabaseManager) -> None:
        """Initialize the report repository.

        Args:
            database_manager: The database manager providing connections.
        """
        self._db = database_manager

    async def upsert_report_status(
        self,
        experiment_id: str,
        status: ReportStatus,
        error: str | None = None,
        computed_at: int | None = None,
    ) -> None:
        """Insert or update the generation status row for an experiment's report."""
        async with self._db.transaction() as connection:
            await connection.execute(
                """
                INSERT INTO experiment_reports (experiment_id, status, error, computed_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(experiment_id) DO UPDATE SET
                    status=excluded.status,
                    error=excluded.error,
                    computed_at=excluded.computed_at
                """,
                (experiment_id, str(status), error, computed_at),
            )

    async def save_run_summaries(self, experiment_id: str, summaries: list[RunSummary]) -> None:
        """Persist the per-run summaries for a completed report.

        Replaces any existing summaries for the experiment, marks the parent row as
        completed, and stamps ``computed_at``.
        """
        async with self._db.transaction(create_new=True) as connection:
            await connection.execute(
                "DELETE FROM report_run_summaries WHERE experiment_id = ?", (experiment_id,)
            )

            if summaries:
                placeholders = ",".join("?" for _ in _RUN_SUMMARY_COLUMNS)
                columns = ",".join(_RUN_SUMMARY_COLUMNS)
                rows = [self._summary_to_row(experiment_id, s) for s in summaries]
                await connection.executemany(
                    "INSERT INTO report_run_summaries ("
                    + columns
                    + ") VALUES ("
                    + placeholders
                    + ")",
                    rows,
                )

            await connection.execute(
                """
                INSERT INTO experiment_reports (experiment_id, status, error, computed_at)
                VALUES (?, ?, NULL, ?)
                ON CONFLICT(experiment_id) DO UPDATE SET
                    status=excluded.status,
                    error=NULL,
                    computed_at=excluded.computed_at
                """,
                (experiment_id, str(ReportStatus.COMPLETED), int(time.time())),
            )

        logger.info("Persisted report with %d run summaries", len(summaries))

    async def get_report_status(
        self, experiment_id: str
    ) -> tuple[ReportStatus, str | None, int | None] | None:
        """Return (status, error, computed_at) for the report, or None if not requested."""
        async with self._db.connection(create_new=True) as connection:
            cursor = await connection.execute(
                "SELECT status, error, computed_at FROM experiment_reports WHERE experiment_id = ?",
                (experiment_id,),
            )
            row = await cursor.fetchone()
        if row is None:
            return None
        return ReportStatus(row["status"]), row["error"], row["computed_at"]

    async def get_run_summaries(self, experiment_id: str) -> list[RunSummary]:
        """Return the stored per-run summaries (with raw AUC) for an experiment."""
        async with self._db.connection(create_new=True) as connection:
            cursor = await connection.execute(
                "SELECT * FROM report_run_summaries WHERE experiment_id = ? ORDER BY run_id ASC",
                (experiment_id,),
            )
            rows = await cursor.fetchall()
        return [self._row_to_summary(row) for row in rows]

    async def delete_reports_for_experiments(self, experiment_ids: list[str]) -> None:
        """Delete report rows (status + run summaries) for the given experiments."""
        if not experiment_ids:
            return
        placeholders = ", ".join("?" for _ in experiment_ids)
        async with self._db.transaction(create_new=True) as connection:
            await connection.execute(
                "DELETE FROM report_run_summaries WHERE experiment_id IN (" + placeholders + ")",
                tuple(experiment_ids),
            )
            await connection.execute(
                "DELETE FROM experiment_reports WHERE experiment_id IN (" + placeholders + ")",
                tuple(experiment_ids),
            )
        logger.info("Deleted reports for experiments %s", experiment_ids)

    @staticmethod
    def _summary_to_row(experiment_id: str, s: RunSummary) -> tuple:
        """Flatten a RunSummary into a column-ordered row tuple."""
        values: dict[str, object] = {
            "run_id": s.id,
            "experiment_id": experiment_id,
            "tool_name": str(s.tool_name),
            "system_name": str(s.api_id.system),
            "chart_name": s.api_id.chart,
            "repetition": s.repetition,
            "status": str(s.status),
            "interactions_count": s.interactions.count,
            "requests_2xx": s.interactions.requests_2xx,
            "requests_4xx": s.interactions.requests_4xx,
            "requests_5xx": s.interactions.requests_5xx,
            "requests_400": s.interactions.requests_400,
            "requests_401": s.interactions.requests_401,
            "requests_403": s.interactions.requests_403,
            "requests_404": s.interactions.requests_404,
            "requests_500": s.interactions.requests_500,
            "requests_503": s.interactions.requests_503,
            "requests_504": s.interactions.requests_504,
            "operation_coverage_count": s.coverage.operation_coverage_count,
            "operation_coverage_percentage": s.coverage.operation_coverage_percentage,
            "total_operations": s.coverage.total_operations,
            "unique_faults_5xx": s.unique_faults_5xx,
            "downstream_unique_faults_5xx": s.downstream_unique_faults_5xx,
            "target_unique_faults_5xx": s.target_unique_faults_5xx,
            "hidden_unique_faults_5xx": s.hidden_unique_faults_5xx,
            "branch_coverage": s.code_coverage.branch_coverage,
            "line_coverage": s.code_coverage.line_coverage,
            "method_coverage": s.code_coverage.method_coverage,
            "total_requests": s.total_requests,
            **s.auc_metrics.model_dump(),
        }
        return tuple(values[col] for col in _RUN_SUMMARY_COLUMNS)

    @staticmethod
    def _row_to_summary(row: aiosqlite.Row) -> RunSummary:
        """Reconstruct a RunSummary (with raw AUC) from a database row."""
        r = dict(row)

        return RunSummary(
            id=r["run_id"],
            experiment_id=r["experiment_id"],
            api_id=APIId.from_str(f"{r['system_name']}/{r['chart_name']}"),
            tool_name=r["tool_name"],
            repetition=r["repetition"],
            status=r["status"],
            interactions=RunInteractions(
                count=r["interactions_count"],
                requests_2xx=r["requests_2xx"],
                requests_4xx=r["requests_4xx"],
                requests_5xx=r["requests_5xx"],
                requests_400=r["requests_400"],
                requests_401=r["requests_401"],
                requests_403=r["requests_403"],
                requests_404=r["requests_404"],
                requests_500=r["requests_500"],
                requests_503=r["requests_503"],
                requests_504=r["requests_504"],
            ),
            coverage=RunOperationCoverage(
                operation_coverage_count=r["operation_coverage_count"],
                operation_coverage_percentage=r["operation_coverage_percentage"],
                total_operations=r["total_operations"],
            ),
            unique_faults_5xx=r["unique_faults_5xx"],
            downstream_unique_faults_5xx=r["downstream_unique_faults_5xx"],
            target_unique_faults_5xx=r["target_unique_faults_5xx"],
            hidden_unique_faults_5xx=r["hidden_unique_faults_5xx"],
            code_coverage=RunCodeCoverage(
                branch_coverage=r["branch_coverage"],
                line_coverage=r["line_coverage"],
                method_coverage=r["method_coverage"],
            ),
            total_requests=r["total_requests"],
            auc_metrics=RunAUCMetrics(**{field: r[field] for field in _AUC_FIELDS}),
        )
