import argparse
import sys

from restberus.client.client import RestberusClient

__all__ = ["cleanup_experiment"]


async def cleanup_experiment(client: RestberusClient, args: argparse.Namespace) -> int:
    """Delete an experiment's runs that did not reach their interaction budget."""
    try:
        result = await client.cleanup_experiment(args.experiment, dry_run=args.dry_run)
    except Exception as e:
        print(f"Failed to clean up experiment {args.experiment}: {e}", file=sys.stderr)
        return 1

    if result.dry_run:
        ids = f": {', '.join(result.deleted_run_ids)}" if result.deleted_run_ids else ""
        print(
            f"Would delete {result.deleted_runs} under-budget run(s) from "
            f"experiment {args.experiment}{ids}."
        )
    else:
        print(
            f"Deleted {result.deleted_runs} under-budget run(s) from experiment {args.experiment}."
        )
    return 0
