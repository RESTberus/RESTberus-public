import asyncio
from unittest.mock import AsyncMock

import pytest

from restberus.common.models.enums import ExperimentStatus, ReportStatus
from restberus.common.models.experiment_report import ExperimentReport
from restberus.server.errors import ExperimentReportError
from tests._fixtures.factories import (
    create_dummy_experiment,
    make_run_auc_metrics,
    make_run_summary,
)

# --- request_experiment_report -------------------------------------------------


@pytest.mark.parametrize(
    "status_return, force, expected_status, should_spawn, should_delete",
    [
        # no existing report -> spawn generation
        (None, False, ReportStatus.GENERATING, True, False),
        # completed report without force -> no-op
        ((ReportStatus.COMPLETED, None, 1), False, ReportStatus.COMPLETED, False, False),
        # failed report -> regenerate (no delete)
        ((ReportStatus.FAILED, "boom", 1), False, ReportStatus.GENERATING, True, False),
        # completed report with force -> delete then regenerate
        ((ReportStatus.COMPLETED, None, 1), True, ReportStatus.GENERATING, True, True),
    ],
    ids=["absent", "completed-noop", "failed-regenerates", "force-regenerates"],
)
async def test_request_report(
    reporter, status_return, force, expected_status, should_spawn, should_delete
):
    reporter.report_repo.get_report_status.return_value = status_return
    reporter._run_report_generation = AsyncMock()

    status = await reporter.request_experiment_report("exp-1", force=force)

    assert status == expected_status
    if should_spawn:
        reporter.report_repo.upsert_report_status.assert_awaited_with(
            "exp-1", ReportStatus.GENERATING
        )
        reporter._run_report_generation.assert_called_once_with("exp-1")
        await asyncio.sleep(0)  # let the spawned task run to avoid un-awaited warnings
    else:
        reporter.report_repo.upsert_report_status.assert_not_awaited()
        reporter._run_report_generation.assert_not_called()

    if should_delete:
        reporter.report_repo.delete_reports_for_experiments.assert_awaited_once_with(["exp-1"])
    else:
        reporter.report_repo.delete_reports_for_experiments.assert_not_awaited()


async def test_request_report_dedupes_in_flight(reporter):
    reporter._active_report_tasks["exp-1"] = object()

    status = await reporter.request_experiment_report("exp-1")

    assert status == ReportStatus.GENERATING
    reporter.report_repo.get_report_status.assert_not_called()


# --- _run_report_generation ----------------------------------------------------


async def test_run_report_generation_persists_summaries(reporter):
    report = ExperimentReport(
        id="exp-1",
        name="n",
        status=ExperimentStatus.COMPLETED,
        total_runs=1,
        total_valid_runs=1,
        runs=[make_run_summary(exp_id="exp-1")],
    )
    reporter.get_experiment_report = AsyncMock(return_value=report)
    reporter._active_report_tasks["exp-1"] = object()

    await reporter._run_report_generation("exp-1")

    reporter.get_experiment_report.assert_awaited_once_with("exp-1", normalize_auc_values=False)
    reporter.report_repo.save_run_summaries.assert_awaited_once_with("exp-1", report.runs)
    assert "exp-1" not in reporter._active_report_tasks


async def test_run_report_generation_failure_marks_failed(reporter):
    reporter.get_experiment_report = AsyncMock(side_effect=ExperimentReportError("no valid runs"))
    reporter._active_report_tasks["exp-1"] = object()

    await reporter._run_report_generation("exp-1")

    reporter.report_repo.upsert_report_status.assert_awaited_once_with(
        "exp-1", ReportStatus.FAILED, error="no valid runs"
    )
    reporter.report_repo.save_run_summaries.assert_not_awaited()
    assert "exp-1" not in reporter._active_report_tasks


# --- get_stored_report ---------------------------------------------------------


async def test_get_stored_report_not_requested(reporter):
    reporter.report_repo.get_report_status.return_value = None
    assert await reporter.get_stored_report("exp-1", False) is None


async def test_get_stored_report_pending_has_no_report(reporter):
    reporter.report_repo.get_report_status.return_value = (ReportStatus.GENERATING, None, None)

    status, error, report = await reporter.get_stored_report("exp-1", False)

    assert status == ReportStatus.GENERATING
    assert report is None
    reporter.report_repo.get_run_summaries.assert_not_called()


async def test_get_stored_report_completed_assembles(reporter):
    reporter.report_repo.get_report_status.return_value = (ReportStatus.COMPLETED, None, 123)
    reporter.report_repo.get_run_summaries.return_value = [
        make_run_summary(run_id="r1", exp_id="exp-1"),
        make_run_summary(run_id="r2", exp_id="exp-1"),
    ]
    reporter.experiment_run_repo.get_experiment.return_value = create_dummy_experiment(
        exp_id="exp-1", name="My Exp"
    )
    reporter.experiment_run_repo.count_runs_for_experiment.return_value = 5

    status, error, report = await reporter.get_stored_report("exp-1", normalize_auc_values=False)

    assert status == ReportStatus.COMPLETED
    assert report.name == "My Exp"
    assert report.total_runs == 5
    assert report.total_valid_runs == 2
    assert [r.id for r in report.runs] == ["r1", "r2"]


async def test_get_stored_report_applies_read_time_normalization(reporter):
    reporter.report_repo.get_report_status.return_value = (ReportStatus.COMPLETED, None, 1)
    reporter.report_repo.get_run_summaries.return_value = [
        make_run_summary(
            run_id="r1", exp_id="exp-1", auc_metrics=make_run_auc_metrics(area_2xx=2.0)
        ),
        make_run_summary(
            run_id="r2", exp_id="exp-1", auc_metrics=make_run_auc_metrics(area_2xx=4.0)
        ),
    ]
    reporter.experiment_run_repo.get_experiment.return_value = create_dummy_experiment(
        exp_id="exp-1"
    )
    reporter.experiment_run_repo.count_runs_for_experiment.return_value = 2

    _, _, report = await reporter.get_stored_report("exp-1", normalize_auc_values=True)

    by_id = {r.id: r for r in report.runs}
    assert by_id["r1"].auc_metrics.area_2xx == 0.5  # 2.0 / max(2.0, 4.0)
    assert by_id["r2"].auc_metrics.area_2xx == 1.0
