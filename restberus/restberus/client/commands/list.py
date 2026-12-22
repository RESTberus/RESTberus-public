import argparse

from restberus.client.client import RestberusClient
from restberus.client.formatting import format_table

__all__ = ["list_experiments"]


async def list_experiments(client: RestberusClient, args: argparse.Namespace) -> int:
    """List all experiments."""
    result = await client.list_experiments()

    if args.format == "table":
        headers = ["ID", "Name", "Status", "Runs", "Done", "Started At"]
        rows = [
            [e.id, e.name, e.status, e.run_count, e.completed_count, e.started_at]
            for e in result.experiments
        ]
        print(format_table(headers, rows))
    else:
        print(result.model_dump_json(indent=2))

    return 0
