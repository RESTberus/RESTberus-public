from restberus.common.models.enums import RunStatus
from restberus.server.persistence.experiment_run_repository import ExperimentRunRepository
from tests._fixtures.factories import create_dummy_experiment, create_dummy_run


async def test_save_and_get_experiment(experiment_repo: ExperimentRunRepository):
    exp = create_dummy_experiment()
    await experiment_repo.save_experiment(exp)

    saved_exp = await experiment_repo.get_experiment(exp.id)
    assert saved_exp is not None
    assert saved_exp.id == exp.id
    assert saved_exp.name == exp.name
    assert saved_exp.status == exp.status


async def test_save_and_get_run(experiment_repo: ExperimentRunRepository):
    exp = create_dummy_experiment()
    await experiment_repo.save_experiment(exp)

    run = create_dummy_run(exp_id=exp.id)
    await experiment_repo.save_run(run)

    saved_run = await experiment_repo.get_run(run.id)
    assert saved_run is not None
    assert saved_run.id == run.id
    assert saved_run.experiment_id == exp.id
    assert saved_run.tool_name == "restler"


async def test_list_experiments(experiment_repo: ExperimentRunRepository):
    exp1 = create_dummy_experiment("exp-1", "Exp 1")
    exp2 = create_dummy_experiment("exp-2", "Exp 2")
    await experiment_repo.save_experiment(exp1)
    await experiment_repo.save_experiment(exp2)

    # exp-1 gets three runs: two terminal (completed, failed) and one still pending.
    await experiment_repo.save_run(create_dummy_run("run-1a", "exp-1", status=RunStatus.COMPLETED))
    await experiment_repo.save_run(create_dummy_run("run-1b", "exp-1", status=RunStatus.FAILED))
    await experiment_repo.save_run(create_dummy_run("run-1c", "exp-1", status=RunStatus.PENDING))

    listings = await experiment_repo.list_experiments()
    by_id = {listing.experiment.id: listing for listing in listings}
    assert "exp-1" in by_id
    assert "exp-2" in by_id

    assert by_id["exp-1"].run_count == 3
    assert by_id["exp-1"].completed_count == 2  # completed + failed, not pending
    assert by_id["exp-2"].run_count == 0
    assert by_id["exp-2"].completed_count == 0


async def test_delete_experiment(experiment_repo: ExperimentRunRepository):
    exp = create_dummy_experiment("exp-del")
    await experiment_repo.save_experiment(exp)

    run = create_dummy_run("run-del", exp.id)
    await experiment_repo.save_run(run)

    await experiment_repo.delete_experiment(exp.id)

    assert await experiment_repo.get_experiment(exp.id) is None
    assert await experiment_repo.get_run(run.id) is None


async def test_delete_runs(experiment_repo: ExperimentRunRepository):
    exp = create_dummy_experiment("exp-dr")
    await experiment_repo.save_experiment(exp)
    for run_id in ("run-1", "run-2", "run-3"):
        await experiment_repo.save_run(create_dummy_run(run_id, exp.id))

    deleted = await experiment_repo.delete_runs(["run-1", "run-2"])

    assert deleted == 2
    assert await experiment_repo.get_run("run-1") is None
    assert await experiment_repo.get_run("run-2") is None
    # The unlisted run and the experiment itself survive.
    assert await experiment_repo.get_run("run-3") is not None
    assert await experiment_repo.get_experiment(exp.id) is not None


async def test_delete_runs_empty_is_noop(experiment_repo: ExperimentRunRepository):
    assert await experiment_repo.delete_runs([]) == 0
