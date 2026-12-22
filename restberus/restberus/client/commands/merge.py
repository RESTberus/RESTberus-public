import argparse
import sys

from restberus.client.client import RestberusClient


async def merge_experiments(client: RestberusClient, args: argparse.Namespace) -> int:
    """Merge source experiments into a target experiment."""
    target_id = args.target_id
    source_ids = args.source_ids

    if target_id in source_ids:
        print("Error: target_id cannot be in the list of source_ids.", file=sys.stderr)
        return 1

    try:
        await client.merge_experiments(target_id, source_ids)
        print(f"Successfully merged experiments {source_ids} into target {target_id}.")
        return 0
    except Exception as e:
        print(f"Failed to merge experiments: {e}", file=sys.stderr)
        return 1
