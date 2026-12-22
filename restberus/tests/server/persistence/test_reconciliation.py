from restberus.common.models.enums import ExperimentStatus, RunStatus
from restberus.server.persistence.experiment_run_repository import ExperimentRunRepository
from tests._fixtures.factories import create_dummy_experiment, create_dummy_run

REASON = "Orphaned by server restart"


async def test_marks_only_running_experiments_cancelled(experiment_repo: ExperimentRunRepository):
    running = create_dummy_experiment("exp-running", "Running Exp")
    running.status = ExperimentStatus.RUNNING
    await experiment_repo.save_experiment(running)

    completed = create_dummy_experiment("exp-completed", "Completed Exp")
    completed.status = ExperimentStatus.COMPLETED
    await experiment_repo.save_experiment(completed)

    affected = await experiment_repo.mark_running_experiments_cancelled(REASON)

    assert affected == ["exp-running"]

    reloaded_running = await experiment_repo.get_experiment("exp-running")
    assert reloaded_running is not None
    assert reloaded_running.status == ExperimentStatus.CANCELLED
    assert REASON in reloaded_running.errors

    reloaded_completed = await experiment_repo.get_experiment("exp-completed")
    assert reloaded_completed is not None
    assert reloaded_completed.status == ExperimentStatus.COMPLETED
    assert not reloaded_completed.errors


async def test_deletes_only_non_terminal_runs(experiment_repo: ExperimentRunRepository):
    await experiment_repo.save_experiment(create_dummy_experiment("exp-1"))
    await experiment_repo.save_run(
        create_dummy_run("run-deploy", "exp-1", status=RunStatus.DEPLOYING)
    )
    await experiment_repo.save_run(
        create_dummy_run("run-tool", "exp-1", status=RunStatus.RUNNING_TOOL)
    )
    await experiment_repo.save_run(
        create_dummy_run("run-pending", "exp-1", status=RunStatus.PENDING)
    )
    await experiment_repo.save_run(
        create_dummy_run("run-completed", "exp-1", status=RunStatus.COMPLETED)
    )
    await experiment_repo.save_run(
        create_dummy_run("run-failed", "exp-1", status=RunStatus.FAILED)
    )

    deleted = await experiment_repo.delete_orphaned_runs()

    assert set(deleted) == {"run-deploy", "run-tool", "run-pending"}

    remaining = {run.id for run in await experiment_repo.list_runs_for_experiment("exp-1")}
    assert remaining == {"run-completed", "run-failed"}
