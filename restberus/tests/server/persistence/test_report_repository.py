from restberus.common.models.enums import ReportStatus
from restberus.server.persistence.experiment_run_repository import ExperimentRunRepository
from restberus.server.persistence.report_repository import ReportRepository
from tests._fixtures.factories import create_dummy_experiment, create_dummy_run, make_run_summary


async def _seed_experiment(
    experiment_repo: ExperimentRunRepository, exp_id: str, run_ids: tuple[str, ...] = ()
) -> None:
    """Seed parent rows: summaries FK-reference experiments(id) and experiment_runs(id)."""
    await experiment_repo.save_experiment(create_dummy_experiment(exp_id=exp_id))
    for run_id in run_ids:
        await experiment_repo.save_run(create_dummy_run(run_id=run_id, exp_id=exp_id))


async def test_status_none_when_not_requested(report_repo: ReportRepository):
    assert await report_repo.get_report_status("missing") is None


async def test_upsert_status_transitions(
    report_repo: ReportRepository, experiment_repo: ExperimentRunRepository
):
    await _seed_experiment(experiment_repo, "exp-1")

    await report_repo.upsert_report_status("exp-1", ReportStatus.GENERATING)
    status, error, computed_at = await report_repo.get_report_status("exp-1")  # type: ignore
    assert status == ReportStatus.GENERATING
    assert error is None

    await report_repo.upsert_report_status("exp-1", ReportStatus.FAILED, error="boom")
    status, error, _ = await report_repo.get_report_status("exp-1")  # type: ignore
    assert status == ReportStatus.FAILED
    assert error == "boom"


async def test_save_and_get_run_summaries_roundtrip(
    report_repo: ReportRepository, experiment_repo: ExperimentRunRepository
):
    await _seed_experiment(experiment_repo, "exp-1", ("run-1", "run-2"))

    summaries = [
        make_run_summary(run_id="run-1", exp_id="exp-1"),
        make_run_summary(run_id="run-2", exp_id="exp-1", interactions_count=200),
    ]
    await report_repo.save_run_summaries("exp-1", summaries)

    status, error, computed_at = await report_repo.get_report_status("exp-1")  # type: ignore
    assert status == ReportStatus.COMPLETED
    assert error is None
    assert computed_at is not None

    loaded = await report_repo.get_run_summaries("exp-1")
    assert [s.id for s in loaded] == ["run-1", "run-2"]

    first = next(s for s in loaded if s.id == "run-1")
    assert first.interactions.count == 100
    assert first.api_id.chart == "service"
    assert first.auc_metrics.area_2xx == 1.0

    second = next(s for s in loaded if s.id == "run-2")
    assert second.interactions.count == 200


async def test_save_run_summaries_replaces_previous(
    report_repo: ReportRepository, experiment_repo: ExperimentRunRepository
):
    await _seed_experiment(experiment_repo, "exp-1", ("old", "new"))

    await report_repo.save_run_summaries("exp-1", [make_run_summary(run_id="old", exp_id="exp-1")])
    await report_repo.save_run_summaries("exp-1", [make_run_summary(run_id="new", exp_id="exp-1")])

    loaded = await report_repo.get_run_summaries("exp-1")
    assert [s.id for s in loaded] == ["new"]


async def test_delete_reports_for_experiments(
    report_repo: ReportRepository, experiment_repo: ExperimentRunRepository
):
    for exp_id in ("exp-1", "exp-2"):
        await _seed_experiment(experiment_repo, exp_id, (f"r-{exp_id}",))
        await report_repo.save_run_summaries(
            exp_id, [make_run_summary(run_id=f"r-{exp_id}", exp_id=exp_id)]
        )

    await report_repo.delete_reports_for_experiments(["exp-1", "exp-2"])

    assert await report_repo.get_report_status("exp-1") is None
    assert await report_repo.get_report_status("exp-2") is None
    assert await report_repo.get_run_summaries("exp-1") == []


async def test_reports_cascade_on_experiment_delete(
    report_repo: ReportRepository, experiment_repo: ExperimentRunRepository
):
    await _seed_experiment(experiment_repo, "exp-1", ("r1",))
    await report_repo.save_run_summaries("exp-1", [make_run_summary(run_id="r1", exp_id="exp-1")])

    await experiment_repo.delete_experiment("exp-1")

    assert await report_repo.get_report_status("exp-1") is None
    assert await report_repo.get_run_summaries("exp-1") == []
