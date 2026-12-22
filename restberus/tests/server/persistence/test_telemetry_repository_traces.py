from restberus.server.persistence.experiment_run_repository import ExperimentRunRepository
from restberus.server.persistence.telemetry_repository import TelemetryRepository
from restberus.server.telemetry.telemetry import TraceSpan
from tests._fixtures.factories import (
    create_dummy_experiment,
    create_dummy_run,
)


def _make_span(
    *,
    trace_id="trace-1",
    span_id="span-1",
    parent_span_id=None,
    start_time_us=0,
    duration_us=100,
    status_code=200,
    method="GET",
    path="/",
    service_name="svc",
):
    return TraceSpan(
        trace_id=trace_id,
        span_id=span_id,
        request_id=trace_id,
        parent_span_id=parent_span_id,
        service_name=service_name,
        start_time_us=start_time_us,
        duration_us=duration_us,
        status_code=status_code,
        method=method,
        path=path,
    )


async def _persist_parent(
    experiment_repo: ExperimentRunRepository, exp_id: str, run_id: str
) -> None:
    exp = create_dummy_experiment(exp_id)
    run = create_dummy_run(run_id, exp_id)
    await experiment_repo.save_experiment(exp)
    await experiment_repo.save_run(run)


async def test_save_and_get_trace_spans(
    telemetry_repo: TelemetryRepository, experiment_repo: ExperimentRunRepository
):
    await _persist_parent(experiment_repo, "exp-spans", "run-spans")

    # Insert intentionally out of start_time_us order.
    spans = [
        _make_span(span_id="s-300", start_time_us=300),
        _make_span(span_id="s-100", start_time_us=100),
        _make_span(span_id="s-200", start_time_us=200),
    ]
    await telemetry_repo.save_trace_spans("run-spans", spans)

    saved = await telemetry_repo.get_trace_spans_for_run("run-spans")
    assert [s.start_time_us for s in saved] == [100, 200, 300]
    assert [s.span_id for s in saved] == ["s-100", "s-200", "s-300"]
    # Fields round-trip correctly.
    assert saved[0].method == "GET"
    assert saved[0].status_code == 200
    assert saved[0].parent_span_id is None

    count = await telemetry_repo.count_trace_spans_for_run("run-spans")
    assert count == 3
