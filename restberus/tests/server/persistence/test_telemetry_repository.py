from restberus.server.persistence.experiment_run_repository import ExperimentRunRepository
from restberus.server.persistence.telemetry_repository import TelemetryRepository
from tests._fixtures.factories import (
    create_dummy_experiment,
    create_dummy_run,
    make_coverage_sample,
    make_traffic_entry,
)


async def test_save_and_get_traffic_entries(
    telemetry_repo: TelemetryRepository, experiment_repo: ExperimentRunRepository
):
    run = create_dummy_run("run-traffic", "exp-1")
    exp = create_dummy_experiment("exp-1")
    await experiment_repo.save_experiment(exp)
    await experiment_repo.save_run(run)

    run_id = run.id
    entries = [
        make_traffic_entry(
            timestamp=1000,
            request_id="r1",
            method="GET",
            path="/api/v1/test",
            status=200,
            res_body='{"status":"ok"}',
        ),
        make_traffic_entry(
            timestamp=1001,
            request_id="r2",
            method="POST",
            path="/api/v1/test",
            status=201,
            res_body='{"id":1}',
        ),
    ]

    await telemetry_repo.save_traffic_entries(run_id, entries)

    saved_entries = await telemetry_repo.get_traffic_entries_for_run(run_id)
    assert len(saved_entries) == 2
    assert saved_entries[0].method == "GET"
    assert saved_entries[1].method == "POST"

    count = await telemetry_repo.count_traffic_entries_for_run(run_id)
    assert count == 2

    timespan = await telemetry_repo.get_traffic_time_span_for_run(run_id)
    assert timespan is not None and timespan >= 1


async def test_save_and_get_coverage_samples(
    telemetry_repo: TelemetryRepository, experiment_repo: ExperimentRunRepository
):
    exp = create_dummy_experiment("exp-cov")
    run = create_dummy_run("run-cov", exp.id)
    await experiment_repo.save_experiment(exp)
    await experiment_repo.save_run(run)

    run_id = run.id
    samples = [
        make_coverage_sample(timestamp=1000),
        make_coverage_sample(
            timestamp=1001,
            covered_branches=6,
            missed_branches=4,
            covered_lines=7,
            missed_lines=3,
            covered_methods=8,
            missed_methods=2,
        ),
    ]

    await telemetry_repo.save_coverage_samples(run_id, samples)

    saved_samples = await telemetry_repo.get_coverage_samples_for_run(run_id)
    assert len(saved_samples) == 2
    assert saved_samples[0].covered_lines == 6
    assert saved_samples[1].covered_lines == 7

    counts = await telemetry_repo.count_coverage_samples_for_run_and_service(run_id)
    sum_samples = sum(counts.values())
    assert sum_samples == 2


async def test_count_traffic_for_runs(
    telemetry_repo: TelemetryRepository, experiment_repo: ExperimentRunRepository
):
    exp = create_dummy_experiment("exp-bulk")
    await experiment_repo.save_experiment(exp)
    run_a = create_dummy_run("run-bulk-a", exp.id)
    run_b = create_dummy_run("run-bulk-b", exp.id)
    await experiment_repo.save_run(run_a)
    await experiment_repo.save_run(run_b)

    await telemetry_repo.save_traffic_entries(
        run_a.id,
        [
            make_traffic_entry(timestamp=1000, request_id="a1"),
            make_traffic_entry(timestamp=1010, request_id="a2"),
        ],
    )
    await telemetry_repo.save_traffic_entries(
        run_b.id, [make_traffic_entry(timestamp=2000, request_id="b1")]
    )

    result = await telemetry_repo.count_traffic_for_runs([run_a.id, run_b.id, "run-missing"])

    assert result[run_a.id] == (2, 10.0)
    assert result[run_b.id] == (1, 0.0)
    assert "run-missing" not in result


async def test_count_coverage_samples_for_runs_and_services(
    telemetry_repo: TelemetryRepository, experiment_repo: ExperimentRunRepository
):
    exp = create_dummy_experiment("exp-cov-bulk")
    await experiment_repo.save_experiment(exp)
    run_a = create_dummy_run("run-cov-a", exp.id)
    run_b = create_dummy_run("run-cov-b", exp.id)
    await experiment_repo.save_run(run_a)
    await experiment_repo.save_run(run_b)

    await telemetry_repo.save_coverage_samples(
        run_a.id,
        [
            make_coverage_sample(timestamp=1000, service_name="svc-a"),
            make_coverage_sample(timestamp=1001, service_name="svc-a"),
            make_coverage_sample(timestamp=1002, service_name="svc-b"),
        ],
    )
    await telemetry_repo.save_coverage_samples(
        run_b.id, [make_coverage_sample(timestamp=1000, service_name="svc-a")]
    )

    result = await telemetry_repo.count_coverage_samples_for_runs_and_services(
        [run_a.id, run_b.id, "run-missing"]
    )

    assert result[run_a.id] == {"svc-a": 2, "svc-b": 1}
    assert result[run_b.id] == {"svc-a": 1}
    assert "run-missing" not in result
