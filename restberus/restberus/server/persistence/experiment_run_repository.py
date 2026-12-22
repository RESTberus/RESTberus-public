"""Repository for experiment and run persistence operations."""

import json
import logging

import aiosqlite

from restberus.common.models.base import APIId
from restberus.common.models.enums import ExperimentStatus, RunStatus
from restberus.server.deployment.deployment_config import DeploymentConfig
from restberus.server.experiment.experiment import Experiment, ExperimentListing
from restberus.server.persistence.database import DatabaseManager
from restberus.server.run.run import Run

logger = logging.getLogger(__name__)


class ExperimentRunRepository:
    """Data access layer for experiments and runs in the SQLite database."""

    def __init__(self, database_manager: DatabaseManager) -> None:
        """Initialize the experiment run repository.

        Args:
            database_manager: The database manager providing connections.
        """
        self._db = database_manager

    async def save_experiment(self, experiment: Experiment) -> None:
        """Save a completed experiment to the database.

        Args:
            experiment: The Experiment object to persist.
        """
        tools = [str(tool) for tool in experiment.config.tools]
        api_servers = [str(api_id) for api_id in experiment.config.api_ids]

        errors = json.dumps(experiment.errors) if experiment.errors else None

        async with self._db.transaction() as connection:
            await connection.execute(
                """
                INSERT INTO experiments (id, name, status, tools, api_servers, started_at, ended_at, config, errors)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status=excluded.status,
                    ended_at=excluded.ended_at,
                    errors=excluded.errors
                """,
                (
                    experiment.id,
                    experiment.name,
                    experiment.status,
                    json.dumps(tools),
                    json.dumps(api_servers),
                    experiment.started_at,
                    experiment.ended_at,
                    experiment.config.model_dump_json(),
                    errors,
                ),
            )
        logger.debug("Experiment saved to database")

    async def save_run(self, run: Run) -> None:
        """Insert or update an experiment run in the database.

        Args:
            run: The ExperimentRun object to persist.
        """
        errors_json = json.dumps(run.errors) if run.errors else None
        deployment_config_json = run.deployment_config.model_dump_json()

        async with self._db.transaction() as connection:
            await connection.execute(
                """
                INSERT INTO experiment_runs (
                    id, experiment_id, tool_name, system_name, chart_name, namespace,
                    repetition, status, interaction_budget, service_deployment_config,
                    started_at, ended_at, errors, tool_execution_seed
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status=excluded.status,
                    ended_at=excluded.ended_at,
                    errors=excluded.errors
                """,
                (
                    run.id,
                    run.experiment_id,
                    run.tool_name,
                    run.system_name,
                    run.chart_name,
                    run.namespace,
                    run.repetition,
                    run.status,
                    run.interaction_budget,
                    deployment_config_json,
                    run.started_at,
                    run.ended_at,
                    errors_json,
                    run.tool_execution_seed,
                ),
            )
        logger.debug("Experiment run saved to database")

    async def mark_running_experiments_cancelled(self, reason: str) -> list[str]:
        """Mark experiments stuck in RUNNING (e.g. orphaned by a crash) as cancelled.

        Intended to run once at startup, when the in-memory active map is empty so no
        experiment can legitimately still be running. ``reason`` is appended to each
        affected experiment's error list. Returns the affected experiment ids.
        """
        async with self._db.transaction(create_new=True) as connection:
            cursor = await connection.execute(
                "SELECT id, errors FROM experiments WHERE status = ?",
                (str(ExperimentStatus.RUNNING),),
            )
            rows = await cursor.fetchall()
            if not rows:
                return []

            ids: list[str] = []
            for row in rows:
                existing = json.loads(row["errors"]) if row["errors"] else []
                existing.append(reason)
                await connection.execute(
                    "UPDATE experiments SET status = ?, errors = ? WHERE id = ?",
                    (str(ExperimentStatus.CANCELLED), json.dumps(existing), row["id"]),
                )
                ids.append(row["id"])
        return ids

    async def delete_orphaned_runs(self) -> list[str]:
        """Delete runs left in a non-terminal state (orphaned by a crash).

        Intended to run once at startup, when the in-memory active map is empty so no
        run can legitimately still be deploying or running. Only runs in ``PENDING``,
        ``DEPLOYING`` or ``RUNNING_TOOL`` are removed; ``COMPLETED`` and ``FAILED`` runs
        are left untouched. Returns the deleted run ids.
        """
        non_terminal = (
            str(RunStatus.PENDING),
            str(RunStatus.DEPLOYING),
            str(RunStatus.RUNNING_TOOL),
        )
        async with self._db.transaction(create_new=True) as connection:
            placeholders = ",".join("?" for _ in non_terminal)
            cursor = await connection.execute(
                f"SELECT id FROM experiment_runs WHERE status IN ({placeholders})",
                non_terminal,
            )
            rows = await cursor.fetchall()
            ids = [row["id"] for row in rows]
            if ids:
                del_placeholders = ",".join("?" for _ in ids)
                await connection.execute(
                    f"DELETE FROM experiment_runs WHERE id IN ({del_placeholders})",
                    tuple(ids),
                )
        return ids

    async def delete_experiment(self, experiment_id: str):
        """Delete an experiment and its associated runs and telemetry.

        Args:
            experiment_id: ID of the experiment to delete.
        """
        async with self._db.transaction() as connection:
            await connection.execute("DELETE FROM experiments WHERE id = ?", (experiment_id,))

    async def delete_runs(self, run_ids: list[str]) -> int:
        """Delete specific runs.

        Args:
            run_ids: IDs of the runs to delete.

        Returns:
            The number of run rows deleted.
        """
        if not run_ids:
            return 0

        placeholders = ",".join("?" for _ in run_ids)
        async with self._db.transaction() as connection:
            cursor = await connection.execute(
                "DELETE FROM experiment_runs WHERE id IN (" + placeholders + ")",
                tuple(run_ids),
            )
            deleted = cursor.rowcount

        logger.debug("Deleted %d run(s) from database", deleted)
        return deleted

    async def merge_experiments(self, target_id: str, source_ids: list[str]) -> bool:
        """Merge multiple source experiments into a target experiment.

        Requirements:
        - Target and sources must exist
        - interaction_budget must match across all

        Args:
            target_id: The ID of the experiment to merge into
            source_ids: The IDs of the experiments to merge from

        Returns:
            True if merged successfully, False if validation fails
        """
        if not source_ids:
            return False

        target = await self.get_experiment(target_id)
        if not target:
            return False

        sources = await self._fetch_source_experiments(source_ids)
        if sources is None:
            return False

        self._validate_interaction_budgets(target, sources)

        new_tools, new_apis, min_start, max_end = self._compute_merged_metadata(target, sources)

        # Replace the target config properties and timestamps
        target.config.tools = list(new_tools)
        target.config.api_ids = list(new_apis)
        target.started_at = min_start
        target.ended_at = max_end

        await self._persist_merged_experiment(target_id, target, sources)

        logger.debug("Merged experiments %s into target %s", source_ids, target_id)
        return True

    async def _fetch_source_experiments(self, source_ids: list[str]) -> list[Experiment] | None:
        """Load every source experiment, or None if any id is missing."""
        sources: list[Experiment] = []
        for src_id in source_ids:
            src = await self.get_experiment(src_id)
            if not src:
                return None
            sources.append(src)
        return sources

    @staticmethod
    def _validate_interaction_budgets(target: Experiment, sources: list[Experiment]) -> None:
        """Raise ValueError if any source's interaction_budget differs from the target's."""
        for src in sources:
            if src.config.interaction_budget != target.config.interaction_budget:
                raise ValueError("Cannot merge experiments with differing interaction_budget")

    @staticmethod
    def _compute_merged_metadata(
        target: Experiment, sources: list[Experiment]
    ) -> tuple[set, set, int | None, int | None]:
        """Union tools/apis across sources and compute the min start / max end timestamps."""
        new_tools = set(target.config.tools)
        new_apis = set(target.config.api_ids)
        min_start = target.started_at
        max_end = target.ended_at

        for src in sources:
            new_tools.update(src.config.tools)
            new_apis.update(src.config.api_ids)

            if src.started_at is not None:
                if min_start is None or src.started_at < min_start:
                    min_start = src.started_at

            if src.ended_at is not None:
                if max_end is None or src.ended_at > max_end:
                    max_end = src.ended_at

        return new_tools, new_apis, min_start, max_end

    async def _persist_merged_experiment(
        self, target_id: str, target: Experiment, sources: list[Experiment]
    ) -> None:
        """Write the merged target config, reassign source runs to it, and delete the sources."""
        async with self._db.transaction(create_new=True) as connection:
            await connection.execute(
                """
                UPDATE experiments
                SET config = ?, started_at = ?, ended_at = ?
                WHERE id = ?
                """,
                (
                    target.config.model_dump_json(),
                    target.started_at,
                    target.ended_at,
                    target_id,
                ),
            )

            # Re-assign each source's runs to the target
            for src in sources:
                await connection.execute(
                    "UPDATE experiment_runs SET experiment_id = ? WHERE experiment_id = ?",
                    (target_id, src.id),
                )
                await connection.execute("DELETE FROM experiments WHERE id = ?", (src.id,))

    async def get_experiment(self, experiment_id: str) -> Experiment | None:
        """Retrieve an experiment by ID."""
        async with self._db.connection(create_new=True) as connection:
            cursor = await connection.execute(
                "SELECT * FROM experiments WHERE id = ?", (experiment_id,)
            )
            row = await cursor.fetchone()

        if row is None:
            return None

        exp = self._row_to_experiment(row)
        exp.runs = await self.list_runs_for_experiment(experiment_id)
        return exp

    async def get_experiment_by_name(self, name: str) -> Experiment | None:
        """Retrieve the most recent experiment by name."""
        async with self._db.connection(create_new=True) as connection:
            # Order by started_at DESC to get the latest one
            cursor = await connection.execute(
                "SELECT * FROM experiments WHERE name = ? ORDER BY started_at DESC LIMIT 1",
                (name,),
            )
            row = await cursor.fetchone()

        if row is None:
            return None

        exp = self._row_to_experiment(row)
        exp.runs = await self.list_runs_for_experiment(exp.id)
        return exp

    async def list_experiments(self, limit: int = 50) -> list[ExperimentListing]:
        """List recent experiments with their run counts.

        ``completed_count`` counts runs in a terminal state (completed or failed),
        matching how run progress is reported elsewhere.
        """
        async with self._db.connection(create_new=True) as connection:
            cursor = await connection.execute(
                """
                SELECT
                    e.*,
                    COALESCE(r.run_count, 0) AS run_count,
                    COALESCE(r.completed_count, 0) AS completed_count
                FROM experiments e
                LEFT JOIN (
                    SELECT
                        experiment_id,
                        COUNT(*) AS run_count,
                        SUM(CASE WHEN status IN ('completed', 'failed') THEN 1 ELSE 0 END) AS completed_count
                    FROM experiment_runs
                    GROUP BY experiment_id
                ) r ON r.experiment_id = e.id
                ORDER BY e.started_at DESC
                LIMIT ?
                """,
                (limit,),
            )
            rows = await cursor.fetchall()

        return [
            ExperimentListing(
                experiment=self._row_to_experiment(row),
                run_count=row["run_count"],
                completed_count=row["completed_count"],
            )
            for row in rows
        ]

    async def get_run(self, run_id: str) -> Run | None:
        """Retrieve an experiment run by ID."""
        async with self._db.connection(create_new=True) as connection:
            cursor = await connection.execute(
                "SELECT * FROM experiment_runs WHERE id = ?", (run_id,)
            )
            row = await cursor.fetchone()

        if row is None:
            return None

        return self._row_to_run(row)

    async def list_runs_for_experiment(self, experiment_id: str) -> list[Run]:
        """List all runs associated with a specific experiment."""
        async with self._db.connection(create_new=True) as connection:
            cursor = await connection.execute(
                "SELECT * FROM experiment_runs WHERE experiment_id = ? ORDER BY started_at ASC",
                (experiment_id,),
            )
            rows = await cursor.fetchall()

        return [self._row_to_run(row) for row in rows]

    async def count_runs_for_experiment(self, experiment_id: str) -> int | None:
        """Count the number of runs associated with a specific experiment.

        Args:
            experiment_id: The unique experiment identifier.

        Returns:
            The count of runs or None if the experiment does not exist.
        """
        async with self._db.connection(create_new=True) as connection:
            cursor = await connection.execute(
                "SELECT COUNT(*) AS count FROM experiment_runs WHERE experiment_id = ?",
                (experiment_id,),
            )
            count_row = await cursor.fetchone()
        if count_row is None:
            return None
        return count_row["count"]

    @staticmethod
    def _row_to_experiment(row: aiosqlite.Row) -> Experiment:
        """Convert a DB row to an experiment dictionary."""
        exp = dict(row)
        # Parse JSON string fields that Pydantic expects as proper types
        if isinstance(exp.get("config"), str):
            exp["config"] = json.loads(exp["config"])
        if isinstance(exp.get("errors"), str):
            exp["errors"] = json.loads(exp["errors"])
        elif exp.get("errors") is None:
            exp["errors"] = []
        return Experiment.model_validate(exp)

    @staticmethod
    def _row_to_run(row: aiosqlite.Row) -> Run:
        """Convert a database row to a Run object."""
        row_dict = dict(row)
        if isinstance(row_dict.get("service_deployment_config"), str):
            row_dict["deployment_config"] = DeploymentConfig.model_validate_json(
                row_dict["service_deployment_config"]
            )
        else:
            row_dict["deployment_config"] = row_dict.get("service_deployment_config")
        row_dict.pop("service_deployment_config", None)

        system_name = row_dict.pop("system_name")
        chart_name = row_dict.pop("chart_name")
        row_dict["api_id"] = APIId.from_str(f"{system_name}/{chart_name}")

        if isinstance(row_dict.get("errors"), str):
            row_dict["errors"] = json.loads(row_dict["errors"])
        elif row_dict.get("errors") is None:
            row_dict["errors"] = []

        return Run.model_validate(row_dict)
