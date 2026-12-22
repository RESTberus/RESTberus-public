"""Manager for orchestrating full experiment lifecycles."""

import asyncio
import logging
import random
import time

from restberus.common.models.base import APIId
from restberus.common.models.enums import ExperimentStatus, RunStatus
from restberus.server.errors import ExperimentNotFoundError
from restberus.server.experiment.experiment import (
    ActiveExperiment,
    Experiment,
    ExperimentConfig,
    ExperimentListing,
)
from restberus.server.logging import bind
from restberus.server.run.run import Run
from restberus.server.run.run_manager import RunManager

from ..context import ExperimentContext
from ..validation import check_runs_validity
from .utils import (
    generate_experiment_id,
    generate_namespace_id,
    generate_run_id,
)

__all__ = [
    "ExperimentExecutor",
]

logger = logging.getLogger(__name__)


class ExperimentExecutor:
    """Orchestrates experiment lifecycle: deploy -> tool run -> telemetry -> cleanup."""

    def __init__(self, ctx: ExperimentContext) -> None:
        self.ctx = ctx
        self.settings = ctx.settings
        self.helm_manager = ctx.helm_manager
        self.k8s_waiter = ctx.k8s_waiter
        self.tool_manager = ctx.tool_manager
        self.api_manager = ctx.api_manager
        self.code_coverage_collector = ctx.code_coverage_collector
        self.traffic_log_collector = ctx.traffic_log_collector
        self.trace_collector = ctx.trace_collector
        self.pod_log_collector = ctx.pod_log_collector
        self.telemetry_repo = ctx.telemetry_repo
        self.experiment_run_repo = ctx.experiment_run_repo
        self.report_repo = ctx.report_repo

        self._active_experiments: dict[str, ActiveExperiment] = {}
        self._experiment_semaphore = asyncio.Semaphore(1)

    async def start_experiment(self, config: ExperimentConfig, name: str) -> Experiment:
        """Create and start a new experiment."""
        exp_id = generate_experiment_id()

        runs = self._build_runs_for_config(config, exp_id)

        # Deterministically shuffle dispatch order
        random.Random(config.seed).shuffle(runs)

        experiment = Experiment(
            id=exp_id,
            name=name,
            config=config,
            runs=runs,
            started_at=int(time.time()),
        )

        task = asyncio.create_task(self._execute_experiment(experiment))
        self._active_experiments[exp_id] = ActiveExperiment(experiment=experiment, task=task)

        logger.info("Started experiment '%s' with %d runs", name, len(runs))
        return experiment

    def _build_runs_for_config(self, config: ExperimentConfig, exp_id: str) -> list[Run]:
        """Build the full set of runs an experiment's config expects."""
        expanded_api_ids = self._expand_api_ids(config.api_ids)

        runs = []
        for tool in config.tools:
            for api_id in expanded_api_ids:
                deployment_config = self.helm_manager.get_deployment_config(
                    system_name=api_id.system, chart_name=api_id.chart
                )

                for r in range(1, config.runs_per_combination + 1):
                    run_id = generate_run_id(tool_name=tool, chart_name=api_id.chart, repetition=r)
                    namespace = generate_namespace_id(
                        tool_name=tool,
                        chart_name=api_id.chart,
                        repetition=r,
                        namespace_prefix=self.settings.k8s_prefix,
                    )
                    runs.append(
                        Run(
                            id=run_id,
                            api_id=api_id,
                            deployment_config=deployment_config,
                            tool_name=tool,
                            interaction_budget=config.interaction_budget,
                            experiment_id=exp_id,
                            namespace=namespace,
                            repetition=r,
                            tool_execution_seed=(config.seed + r) * 1000
                            if config.set_tool_execution_seed
                            else None,
                        )
                    )
        return runs

    def _expand_api_ids(self, api_ids: list[APIId]) -> list[APIId]:
        expanded_api_ids = []
        for api_id in api_ids:
            if api_id.is_generic():
                system_charts = self.helm_manager.list_available_charts(system_name=api_id.system)
                if not system_charts:
                    logger.warning("Wildcard expansion for %s found no charts", api_id)
                expanded_api_ids.extend(system_charts)
            else:
                expanded_api_ids.append(api_id)
        return expanded_api_ids

    async def resolve_experiment(self, identifier: str) -> Experiment | None:
        """Resolve an identifier (ID or name) to an experiment."""
        # 1. Try exact ID match in active experiments
        if identifier in self._active_experiments:
            return self._active_experiments[identifier].experiment

        # 2. Try exact ID match in repository
        exp = await self.experiment_run_repo.get_experiment(identifier)
        if exp:
            return exp

        # 3. Try name match in active experiments (most recent first)
        active_by_name = [
            ae.experiment
            for ae in self._active_experiments.values()
            if ae.experiment.name == identifier
        ]
        if active_by_name:
            # Sort by started_at DESC
            active_by_name.sort(
                key=lambda x: x.started_at if x.started_at is not None else 0, reverse=True
            )
            return active_by_name[0]

        # 4. Try name match in repository
        return await self.experiment_run_repo.get_experiment_by_name(identifier)

    def list_active_experiments(self) -> list[Experiment]:
        """List all experiments currently in memory."""
        return [exp.experiment for exp in self._active_experiments.values()]

    async def list_all_experiments(self, limit: int = 50) -> list[ExperimentListing]:
        """List active and completed experiments with their run counts.

        Active experiments are counted from their in-memory runs; completed ones use the
        counts computed by the repository. Active entries win when an experiment appears
        in both.
        """
        by_id: dict[str, ExperimentListing] = {}
        for exp in self.list_active_experiments():
            completed_count = sum(
                1 for r in exp.runs if r.status in (RunStatus.COMPLETED, RunStatus.FAILED)
            )
            by_id[exp.id] = ExperimentListing(exp, len(exp.runs), completed_count)

        for listing in await self.experiment_run_repo.list_experiments(limit=limit):
            by_id.setdefault(listing.experiment.id, listing)

        return list(by_id.values())

    async def delete_experiment(self, experiment_id: str):
        """Delete an experiment completely from the database."""
        # cancel if running
        if experiment_id in self._active_experiments:
            await self.cancel_experiment(experiment_id)
        await self.experiment_run_repo.delete_experiment(experiment_id)

    async def merge_experiments(self, target_id: str, source_ids: list[str]) -> bool:
        """Merge multiple source experiments into a target experiment."""
        # Check if experiments are running, if so return False to indicate merge cannot be performed
        for exp_id in [target_id] + source_ids:
            if exp_id in self._active_experiments:
                logger.warning("Cannot merge experiment %s because it is currently running", exp_id)
                return False

        merged = await self.experiment_run_repo.merge_experiments(target_id, source_ids)
        if merged:
            # Reports of the target and sources are now stale (runs changed / sources gone).
            await self.report_repo.delete_reports_for_experiments([target_id] + source_ids)
        return merged

    async def _get_experiment_runs(self, experiment: Experiment) -> list[Run]:
        """Return an experiment's runs, loading them from the repository if not in memory."""
        if experiment.runs:
            return experiment.runs
        return await self.experiment_run_repo.list_runs_for_experiment(experiment.id)

    async def _find_invalid_runs(self, experiment: Experiment) -> list[Run]:
        """Return the experiment's runs that fail the validity checks."""
        runs = await self._get_experiment_runs(experiment)
        validity = await check_runs_validity(runs, self.telemetry_repo)
        return [run for run in runs if not validity[run.id]]

    async def _delete_invalid_runs(self, experiment: Experiment) -> list[Run]:
        """Delete the experiment's runs that are invalid."""
        invalid_runs = await self._find_invalid_runs(experiment)
        await self.experiment_run_repo.delete_runs([run.id for run in invalid_runs])
        return invalid_runs

    async def cleanup_experiment(
        self, experiment_id: str, dry_run: bool = False
    ) -> list[Run] | None:
        """Delete an experiment's runs that fell short of their interaction budget.

        With ``dry_run`` the invalid runs are reported but left in place (and no reports
        are invalidated).
        """
        if experiment_id in self._active_experiments:
            raise ValueError("Cannot clean up a running experiment")

        experiment = await self.experiment_run_repo.get_experiment(experiment_id)
        if experiment is None:
            return None

        invalid_runs = await self._find_invalid_runs(experiment)
        if not dry_run:
            await self.experiment_run_repo.delete_runs([run.id for run in invalid_runs])
            if invalid_runs:
                # The stored report no longer reflects the surviving runs.
                await self.report_repo.delete_reports_for_experiments([experiment.id])

        logger.info("Cleaned up %d invalid run(s) (dry_run=%s)", len(invalid_runs), dry_run)
        return invalid_runs

    async def retry_experiment(self, experiment_id: str) -> Experiment | None:
        """Re-run an experiment's invalid combinations."""
        if experiment_id in self._active_experiments:
            raise ValueError("Cannot retry a running experiment")

        experiment = await self.experiment_run_repo.get_experiment(experiment_id)
        if experiment is None:
            return None

        deleted = await self._delete_invalid_runs(experiment)
        deleted_ids = {run.id for run in deleted}
        remaining = [run for run in experiment.runs if run.id not in deleted_ids]

        # Combinations the config expects but that have no surviving run.
        present = {(r.tool_name, str(r.api_id), r.repetition) for r in remaining}
        missing = [
            run
            for run in self._build_runs_for_config(experiment.config, experiment.id)
            if (run.tool_name, str(run.api_id), run.repetition) not in present
        ]

        # The stored report no longer reflects the runs after deletion/retry.
        if deleted or missing:
            await self.report_repo.delete_reports_for_experiments([experiment.id])

        if not missing:
            return experiment

        experiment.runs = remaining + missing
        experiment.status = ExperimentStatus.RUNNING
        experiment.ended_at = None

        # shuffle runs
        random.Random(experiment.config.seed).shuffle(missing)

        task = asyncio.create_task(self._execute_experiment(experiment, runs_to_execute=missing))
        self._active_experiments[experiment.id] = ActiveExperiment(experiment=experiment, task=task)

        logger.info("Retrying %d run(s)", len(missing))
        return experiment

    async def cancel_experiment(self, experiment_id: str, timeout_seconds: int = 5) -> None:
        """Cancel a running experiment."""
        if experiment_id not in self._active_experiments:
            raise ExperimentNotFoundError(
                f"Experiment {experiment_id} not found or already finished"
            )

        active_experiment = self._active_experiments[experiment_id]

        if active_experiment.experiment.status in (
            ExperimentStatus.CANCELLED,
            ExperimentStatus.COMPLETED,
        ):
            logger.debug("Experiment already cancelled")
            return

        active_experiment.experiment.status = ExperimentStatus.CANCELLED
        for run_task in active_experiment.run_tasks:
            run_task.cancel()
        active_experiment.task.cancel()

        try:
            await asyncio.wait_for(active_experiment.task, timeout=timeout_seconds)
        except TimeoutError:
            logger.warning(
                "Experiment %s did not finish within %s seconds", experiment_id, timeout_seconds
            )

        if experiment_id in self._active_experiments:
            del self._active_experiments[experiment_id]
        logger.info("Cancelled experiment")

    async def shutdown(self) -> None:
        """Graceful shutdown: cancel all experiments and cleanup."""
        if len(self._active_experiments) == 0:
            return

        logger.info(
            "ExperimentManager shutting down: cancelling %d experiments",
            len(self._active_experiments),
        )

        ids = list(self._active_experiments.keys())
        for exp_id in ids:
            try:
                await self.cancel_experiment(exp_id)
            except Exception as e:
                logger.error("Error cancelling experiment %s during shutdown: %s", exp_id, e)

    async def _execute_experiment(
        self, experiment: Experiment, runs_to_execute: list[Run] | None = None
    ) -> None:
        """Background task to run experiment combinations.

        ``runs_to_execute`` defaults to all of the experiment's runs (a fresh start); a retry
        passes only the freshly created runs so surviving runs are left untouched.
        """
        if runs_to_execute is None:
            runs_to_execute = experiment.runs
        async with self._experiment_semaphore:
            experiment.status = ExperimentStatus.RUNNING
            run_tasks = self._active_experiments[experiment.id].run_tasks

            with bind(experiment_id=experiment.id):
                try:
                    await self.experiment_run_repo.save_experiment(experiment)

                    semaphore = asyncio.Semaphore(experiment.config.max_parallel_runs)

                    for i, run in enumerate(runs_to_execute):
                        stagger = i * self.settings.run_start_stagger_seconds
                        run_tasks.append(
                            asyncio.create_task(
                                self._execute_run(experiment, run, semaphore, initial_delay=stagger)
                            )
                        )

                    # return_exceptions=True so one run's failure (or cancellation) never
                    # tears down the others; a plain gather (not a TaskGroup) also avoids the
                    # surprising ExceptionGroup re-raise that would skip terminal bookkeeping.
                    results = await asyncio.gather(*run_tasks, return_exceptions=True)

                    self._process_run_results(results, experiment)

                    logger.info(
                        "Experiment finished with status=%s",
                        experiment.status,
                    )
                except asyncio.CancelledError:
                    experiment.status = ExperimentStatus.CANCELLED
                    logger.debug("Experiment execution cancelled")
                    return
                except Exception as e:
                    logger.exception("Experiment failed with error: %s", e)
                    experiment.add_error(str(e))
                    if experiment.status != ExperimentStatus.CANCELLED:
                        experiment.status = ExperimentStatus.COMPLETED
                finally:
                    await self._persist_terminal_state(experiment)

    @staticmethod
    def _process_run_results(results: list, experiment: Experiment) -> None:
        """Record errors from failed runs and mark the experiment COMPLETED unless cancelled."""
        for result in results:
            if isinstance(result, Exception) and not isinstance(result, asyncio.CancelledError):
                experiment.add_error(str(result))

        if experiment.status != ExperimentStatus.CANCELLED:
            experiment.status = ExperimentStatus.COMPLETED

    async def _persist_terminal_state(self, experiment: Experiment) -> None:
        """Persist terminal experiment state and non-pending runs, then drop it from active map."""
        experiment.ended_at = int(time.time())
        # Persist terminal experiment state and all non-pending runs.
        if experiment.status in (
            ExperimentStatus.COMPLETED,
            ExperimentStatus.CANCELLED,
        ):
            await self.experiment_run_repo.save_experiment(experiment)
            for run in experiment.runs:
                if run.status != RunStatus.PENDING:
                    await self.experiment_run_repo.save_run(run)

        # Remove from active map if not already removed by cancel
        if experiment.id in self._active_experiments:
            del self._active_experiments[experiment.id]

    def _build_retry_run(self, run: Run) -> Run:
        """Clone a failed run as a fresh retry with a new id, namespace, and retry_count."""
        return Run(
            id=generate_run_id(
                tool_name=run.tool_name, chart_name=run.chart_name, repetition=run.repetition
            ),
            api_id=run.api_id,
            deployment_config=run.deployment_config,
            tool_name=run.tool_name,
            interaction_budget=run.interaction_budget,
            experiment_id=run.experiment_id,
            namespace=generate_namespace_id(
                tool_name=run.tool_name,
                chart_name=run.chart_name,
                repetition=run.repetition,
                namespace_prefix=self.settings.k8s_prefix,
            ),
            repetition=run.repetition,
            retry_count=run.retry_count + 1,
            tool_execution_seed=run.tool_execution_seed,
        )

    async def _execute_run(
        self,
        experiment: Experiment,
        run: Run,
        semaphore: asyncio.Semaphore,
        initial_delay: float = 0.0,
    ) -> None:
        """Execute a single run, retrying as a fresh run on failure.

        On failure, the failed run is
        kept as FAILED with its telemetry intact and a new Run is spawned (new id and
        namespace) until it completes or ``max_run_attempts`` is reached.
        """
        async with semaphore:
            if initial_delay > 0:
                await asyncio.sleep(initial_delay)
            current = run
            while True:
                if experiment.status == ExperimentStatus.CANCELLED:
                    return

                run_manager = RunManager(
                    settings=self.settings,
                    run=current,
                    helm_manager=self.helm_manager,
                    k8s_waiter=self.k8s_waiter,
                    tool_manager=self.tool_manager,
                    code_coverage_collector=self.code_coverage_collector,
                    traffic_log_collector=self.traffic_log_collector,
                    trace_collector=self.trace_collector,
                    pod_log_collector=self.pod_log_collector,
                    api_manager=self.api_manager,
                    telemetry_repo=self.telemetry_repo,
                    experiment_run_repo=self.experiment_run_repo,
                )

                await run_manager.run()

                if current.status == RunStatus.COMPLETED:
                    return

                if current.retry_count + 1 >= self.settings.max_run_attempts:
                    logger.error(
                        "Exhausted %d attempts",
                        self.settings.max_run_attempts,
                    )
                    return

                retry = self._build_retry_run(current)
                experiment.runs.append(retry)
                logger.warning(
                    "Failed (retry_count=%d); retrying as %s",
                    current.retry_count,
                    retry.id,
                )
                current = retry
