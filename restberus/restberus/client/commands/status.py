import argparse
import logging

from restberus.client.client import RestberusClient
from restberus.client.formatting import format_table

__all__ = ["status_experiment"]

logger = logging.getLogger(__name__)


async def status_experiment(client: RestberusClient, args: argparse.Namespace) -> int:
    """Get detailed experiment status."""
    result = await client.get_experiment_status(args.experiment)
    if args.format == "table":
        headers = ["Run ID", "Tool", "API Server", "Rep", "Status", "Error"]
        rows = [
            [r.id, r.tool_name, r.api_id, r.repetition, r.status, "; ".join(r.errors)]
            for r in result.runs
        ]
        print(f"Experiment: {result.name} ({result.status})")
        print(f"Progress: {result.progress:.1f}%")
        print(format_table(headers, rows))
    else:
        print(result.model_dump_json(indent=2))
    return 0
