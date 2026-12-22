import argparse

from restberus.client.client import RestberusClient

__all__ = ["cancel_experiment"]


async def cancel_experiment(client: RestberusClient, args: argparse.Namespace) -> int:
    """Cancel a running experiment."""
    await client.cancel_experiment(args.experiment)
    print(f"Experiment {args.experiment} cancellation requested.")
    return 0
