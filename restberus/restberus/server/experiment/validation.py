"""Run-validity checks, shared by execution (cleanup/retry) and reporting (valid-run filtering).

``validate_run`` is the pure decision (no I/O, trivially unit-testable); ``check_runs_validity``
is the async wrapper that fetches a batch of runs' interaction counts with a bulk query and
delegates to it. Both the executor and the report assembler call ``check_runs_validity`` so
validity is defined in exactly one place.
"""

from restberus.common.models.enums import RunStatus
from restberus.server.persistence.telemetry_repository import TelemetryRepository
from restberus.server.run.run import Run

__all__ = [
    "validate_run",
    "check_run_validity",
    "check_runs_validity",
]


def validate_run(interaction_count: int, interaction_budget: int) -> bool:
    """Decide whether a completed run met its interaction budget.

    Code coverage is deliberately not a validity criterion: sampling is best effort, so sparse
    or missing samples do not invalidate an otherwise complete run.
    """
    return interaction_count >= interaction_budget


async def check_run_validity(run: Run, telemetry_repo: TelemetryRepository) -> bool:
    """Decide whether a single completed run met its interaction budget.

    Thin wrapper over :func:`check_runs_validity` so validity is defined in exactly one place.
    """
    validity = await check_runs_validity([run], telemetry_repo)
    return validity[run.id]


async def check_runs_validity(
    runs: list[Run], telemetry_repo: TelemetryRepository
) -> dict[str, bool]:
    """Decide validity for many runs using one bulk telemetry query.

    Semantically equivalent to calling :func:`check_run_validity` once per run, but fetches all
    counts with a single GROUP BY query over the existing covering index instead of one
    connection and one query per run.

    FAILED runs are invalid. Runs that are not COMPLETED are not validated and are treated as
    valid. COMPLETED runs are checked against their interaction budget.

    Args:
        runs: The runs to validate.
        telemetry_repo: Repository providing telemetry counts.

    Returns:
        A mapping of run_id to its validity.
    """
    validity = {run.id: run.status != RunStatus.FAILED for run in runs}

    completed = [run for run in runs if run.status == RunStatus.COMPLETED]
    if not completed:
        return validity

    traffic = await telemetry_repo.count_traffic_for_runs([run.id for run in completed])
    for run in completed:
        count, _ = traffic.get(run.id, (0, None))
        validity[run.id] = validate_run(
            interaction_count=count,
            interaction_budget=run.interaction_budget,
        )
    return validity
