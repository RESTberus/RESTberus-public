import argparse
import logging
import sys
from datetime import datetime

from restberus.client.client import RestberusClient
from restberus.common.models.dto.responses import ExperimentStatusResponse, RunStatus

__all__ = ["start_experiment"]

logger = logging.getLogger(__name__)


def merge_strings(str_list: list[str]) -> str:
    """Merge a list of strings into a single comma-separated string."""
    return " | ".join(str_list)


def print_progress(status: ExperimentStatusResponse) -> None:
    """Print experiment progress to stderr."""
    successful = [r for r in status.runs if r.status == RunStatus.COMPLETED]
    failed = [r for r in status.runs if r.status == RunStatus.FAILED]
    completed = len(successful) + len(failed)
    total = len(status.runs)

    splits = [
        f"Progress: {status.progress:>.1f}%",
        f"{completed}/{total} runs done",
        f"Status: {status.status}",
    ]

    if len(failed) > 0:
        splits.append(f"Failed: {len(failed)}")

    if len(successful) > 0:
        splits.append(f"Successful: {len(successful)}")

    sys.stderr.write("\r" + merge_strings(splits) + " " * 10)
    sys.stderr.flush()


def print_results(status: ExperimentStatusResponse) -> None:
    """Print final experiment results to stdout."""
    started_at = (
        datetime.fromtimestamp(status.started_at).isoformat() if status.started_at else "N/A"
    )
    ended_at = datetime.fromtimestamp(status.ended_at).isoformat() if status.ended_at else "N/A"

    print(f"Experiment '{status.name}' ({status.id}) completed with status: {status.status}")
    print(f"Started at: {started_at}, Ended at: {ended_at}")
    print(f"Errors: {status.errors}")
    print("Runs:")

    for run in status.runs:
        started_at = datetime.fromtimestamp(run.started_at).isoformat() if run.started_at else "N/A"
        ended_at = datetime.fromtimestamp(run.ended_at).isoformat() if run.ended_at else "N/A"

        print(f"  - Run ID: {run.id}, Tool: {run.tool_name}, API Server: {run.api_id}")
        print(f"    Status: {run.status}, Started at: {started_at}, Ended at: {ended_at}")
        if run.errors:
            print(f"    Error: {'; '.join(run.errors)}")


async def start_experiment(client: RestberusClient, args: argparse.Namespace) -> int:
    """Start a new experiment, optionally waiting for completion."""
    tools = [t.strip() for t in args.tools.split(",")]
    apis = [a.strip() for a in args.apis.split(",")]

    logger.info("Starting experiment '%s'...", args.name)
    result = await client.start_experiment(
        name=args.name,
        tools=tools,
        api_servers=apis,
        interaction_budget=args.interactions,
        runs_per_combination=args.repetitions,
        max_parallel_runs=args.max_parallel_runs,
        set_tool_execution_seed=args.set_tool_execution_seed,
    )

    if args.fire_and_forget:
        print(result.model_dump_json(indent=2))
        return 0

    exp_id = result.id
    logger.info("Experiment submitted: %s - polling for completion...", exp_id)
    result = await client.wait_for_experiment(exp_id, on_progress=print_progress)
    print("\n")  # New line after progress
    print_results(result)

    return 0
