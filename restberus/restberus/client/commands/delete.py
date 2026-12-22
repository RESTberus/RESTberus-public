import argparse
import sys

from restberus.client.client import RestberusClient


async def delete_experiment(client: RestberusClient, args: argparse.Namespace) -> int:
    """Delete an experiment completely from the database."""
    try:
        await client.delete_experiment(args.experiment_id)
        print(f"Experiment {args.experiment_id} deleted successfully.")
        return 0
    except Exception as e:
        print(f"Failed to delete experiment {args.experiment_id}: {e}", file=sys.stderr)
        return 1
