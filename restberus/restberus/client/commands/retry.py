import argparse
import logging

from restberus.client.client import RestberusClient
from restberus.client.commands.start import print_progress, print_results

__all__ = ["retry_experiment"]

logger = logging.getLogger(__name__)


async def retry_experiment(client: RestberusClient, args: argparse.Namespace) -> int:
    """Re-run an experiment's under-budget runs, optionally waiting for completion."""
    logger.info("Retrying experiment '%s'...", args.experiment)
    result = await client.retry_experiment(args.experiment)

    if args.fire_and_forget:
        print(result.model_dump_json(indent=2))
        return 0

    exp_id = result.id
    logger.info("Retry submitted: %s - polling for completion...", exp_id)
    result = await client.wait_for_experiment(exp_id, on_progress=print_progress)
    print("\n")  # New line after progress
    print_results(result)

    return 0
