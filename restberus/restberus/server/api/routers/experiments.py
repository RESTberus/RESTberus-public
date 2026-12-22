"""API router for experiment orchestration."""

from fastapi import APIRouter, Depends, HTTPException, Request

from restberus.common.models.base import APIId
from restberus.common.models.dto.requests import MergeExperimentRequest
from restberus.server.api.models.experiments import (
    CleanupResponse,
    ExperimentListResponse,
    ExperimentReportResponse,
    ExperimentStatusResponse,
    ExperimentSummary,
    RunStatusResponse,
    StartExperimentRequest,
)
from restberus.server.experiment.experiment import ExperimentConfig, RunStatus
from restberus.server.experiment.manager import ExperimentManager
from restberus.server.registry import ServiceRegistry

router = APIRouter(prefix="/experiments", tags=["experiments"])


def get_manager(request: Request) -> ExperimentManager:
    """Dependency to get the ExperimentManager from app state."""
    return request.app.state.experiment_manager


def get_registry(request: Request) -> ServiceRegistry:
    """Dependency to get the ServiceRegistry from app state."""
    return request.app.state.registry


def _calc_progress(runs: list[RunStatusResponse]) -> float:
    """Calculate experiment progress percentage."""
    if not runs:
        return 100.0
    completed = sum(1 for r in runs if r.status in (RunStatus.COMPLETED, RunStatus.FAILED))
    return (completed / len(runs)) * 100.0


def _run_to_response(run) -> RunStatusResponse:
    """Project an internal Run onto its public response shape."""
    return RunStatusResponse(
        id=run.id,
        tool_name=run.tool_name,
        api_id=run.api_id,
        repetition=run.repetition,
        retry_count=run.retry_count,
        status=run.status,
        started_at=run.started_at,
        ended_at=run.ended_at,
        errors=run.errors,
    )


def _experiment_to_response(exp) -> ExperimentStatusResponse:
    """Project an internal Experiment onto its public response shape."""
    runs = [_run_to_response(r) for r in exp.runs]
    return ExperimentStatusResponse(
        id=exp.id,
        name=exp.name,
        status=exp.status,
        started_at=exp.started_at,
        ended_at=exp.ended_at,
        runs=runs,
        errors=exp.errors,
        progress=_calc_progress(runs),
    )


@router.post("", response_model=ExperimentStatusResponse, status_code=202)
async def start_experiment(
    request: StartExperimentRequest,
    manager: ExperimentManager = Depends(get_manager),
    registry: ServiceRegistry = Depends(get_registry),
) -> ExperimentStatusResponse:
    """Submit a new experiment for execution."""
    api_ids = []
    for a in request.api_ids:
        try:
            api_id = APIId.from_str(a)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        if not registry.has_system(api_id.system):
            raise HTTPException(status_code=400, detail=f"Unknown system: {api_id.system}")
        api_ids.append(api_id)

    tools = []
    for t in request.tools:
        if not registry.has_tool(t):
            raise HTTPException(status_code=400, detail=f"Unknown tool: {t}")
        tools.append(t)

    config = ExperimentConfig(
        tools=tools,
        api_ids=api_ids,
        interaction_budget=request.interaction_budget,
        runs_per_combination=request.runs_per_combination,
        max_parallel_runs=request.max_parallel_runs,
        seed=request.seed,
        set_tool_execution_seed=request.set_tool_execution_seed,
    )
    experiment = await manager.executor.start_experiment(config=config, name=request.name)
    return _experiment_to_response(experiment)


@router.get("", response_model=ExperimentListResponse)
async def list_experiments(
    manager: ExperimentManager = Depends(get_manager),
) -> dict:
    """List all experiments (active and completed)."""
    listings = await manager.executor.list_all_experiments()
    summaries = [
        ExperimentSummary(
            id=listing.experiment.id,
            name=listing.experiment.name,
            status=listing.experiment.status,
            started_at=listing.experiment.started_at or 0,
            run_count=listing.run_count,
            completed_count=listing.completed_count,
        )
        for listing in listings
    ]
    return {"experiments": summaries}


@router.get("/{experiment_id}", response_model=ExperimentStatusResponse)
async def get_experiment_status(
    experiment_id: str,
    manager: ExperimentManager = Depends(get_manager),
) -> ExperimentStatusResponse:
    """Get detailed status of an experiment."""
    exp = await manager.executor.resolve_experiment(experiment_id)
    if not exp:
        raise HTTPException(status_code=404, detail=f"Experiment {experiment_id} not found")
    return _experiment_to_response(exp)


@router.post("/{experiment_id}/cancel", status_code=204)
async def cancel_experiment(
    experiment_id: str,
    manager: ExperimentManager = Depends(get_manager),
) -> None:
    """Cancel a running experiment."""
    exp = await manager.executor.resolve_experiment(experiment_id)
    if not exp:
        raise HTTPException(status_code=404, detail=f"Experiment {experiment_id} not found")
    await manager.executor.cancel_experiment(exp.id)


@router.delete("/{experiment_id}", status_code=204)
async def delete_experiment(
    experiment_id: str,
    manager: ExperimentManager = Depends(get_manager),
) -> None:
    """Delete an experiment completely from the database."""
    # Enforce UUID (no name resolution for destructive operation)
    if not await manager.executor.delete_experiment(experiment_id):
        raise HTTPException(status_code=404, detail=f"Experiment {experiment_id} not found")


@router.post("/{experiment_id}/cleanup", response_model=CleanupResponse)
async def cleanup_experiment(
    experiment_id: str,
    dry_run: bool = False,
    manager: ExperimentManager = Depends(get_manager),
) -> CleanupResponse:
    """Delete an experiment's runs that did not reach their interaction budget.

    With ``dry_run=true`` nothing is deleted; the response previews the runs that would
    be removed.
    """
    exp = await manager.executor.resolve_experiment(experiment_id)
    if not exp:
        raise HTTPException(status_code=404, detail=f"Experiment {experiment_id} not found")

    try:
        deleted = await manager.executor.cleanup_experiment(exp.id, dry_run=dry_run)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    if deleted is None:
        raise HTTPException(status_code=404, detail=f"Experiment {experiment_id} not found")

    return CleanupResponse(
        experiment_id=exp.id,
        dry_run=dry_run,
        deleted_runs=len(deleted),
        deleted_run_ids=[run.id for run in deleted],
    )


@router.post("/{experiment_id}/retry", response_model=ExperimentStatusResponse, status_code=202)
async def retry_experiment(
    experiment_id: str,
    manager: ExperimentManager = Depends(get_manager),
) -> ExperimentStatusResponse:
    """Re-run an experiment's under-budget combinations."""
    exp = await manager.executor.resolve_experiment(experiment_id)
    if not exp:
        raise HTTPException(status_code=404, detail=f"Experiment {experiment_id} not found")

    try:
        result = await manager.executor.retry_experiment(exp.id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    if result is None:
        raise HTTPException(status_code=404, detail=f"Experiment {experiment_id} not found")

    return _experiment_to_response(result)


@router.post("/merge", status_code=204)
async def merge_experiments(
    request: MergeExperimentRequest,
    manager: ExperimentManager = Depends(get_manager),
) -> None:
    """Merge multiple source experiments into a target experiment."""
    try:
        if not await manager.executor.merge_experiments(request.target_id, request.source_ids):
            raise HTTPException(
                status_code=400,
                detail="Failed to merge experiments. Ensure target and all sources exist based on explicitly provided IDs and that none are currently running.",
            )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/{experiment_id}/runs/{run_id}", response_model=RunStatusResponse)
async def get_run_status(
    experiment_id: str,
    run_id: str,
    manager: ExperimentManager = Depends(get_manager),
) -> RunStatusResponse:
    """Get status of an individual run."""
    exp = await manager.executor.resolve_experiment(experiment_id)
    if not exp:
        raise HTTPException(status_code=404, detail=f"Experiment {experiment_id} not found")

    for run in exp.runs:
        if run.id == run_id:
            return _run_to_response(run)

    raise HTTPException(
        status_code=404, detail=f"Run {run_id} not found in experiment {experiment_id}"
    )


@router.post("/{experiment_id}/report", response_model=ExperimentReportResponse, status_code=202)
async def request_experiment_report(
    experiment_id: str,
    force: bool = False,
    manager: ExperimentManager = Depends(get_manager),
) -> ExperimentReportResponse:
    """Request background generation of an experiment's report.

    Returns the current generation status. A completed report is reused unless
    ``force=true`` is passed, which discards it and regenerates.
    """
    exp = await manager.executor.resolve_experiment(experiment_id)
    if not exp:
        raise HTTPException(status_code=404, detail=f"Experiment {experiment_id} not found")

    status = await manager.reporter.request_experiment_report(exp.id, force=force)
    return ExperimentReportResponse(experiment_id=exp.id, status=status)


@router.get("/{experiment_id}/report", response_model=ExperimentReportResponse)
async def get_experiment_report(
    experiment_id: str,
    normalize_auc_values: bool = True,
    manager: ExperimentManager = Depends(get_manager),
) -> ExperimentReportResponse:
    """Get a generated report. Poll this until ``status`` is ``completed``.

    AUC normalization is applied at read time per ``normalize_auc_values``.
    """
    exp = await manager.executor.resolve_experiment(experiment_id)
    if not exp:
        raise HTTPException(status_code=404, detail=f"Experiment {experiment_id} not found")

    result = await manager.reporter.get_stored_report(
        exp.id, normalize_auc_values=normalize_auc_values
    )
    if result is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"No report requested for experiment {experiment_id}. "
                "POST to this endpoint to request generation."
            ),
        )

    status, error, report = result
    return ExperimentReportResponse(experiment_id=exp.id, status=status, error=error, report=report)
