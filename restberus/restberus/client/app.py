"""CLI application for the restberus client."""

import argparse
import asyncio
import json
import logging
import sys

from restberus.client.client import RestberusClient
from restberus.client.commands import register_commands
from restberus.client.errors import RestberusClientError

logger = logging.getLogger(__name__)


async def _cmd_health(client: RestberusClient, args: argparse.Namespace) -> int:
    """Check server health."""
    result = await client.healthz()
    print(json.dumps(result, indent=2))
    return 0


def _build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser with all command groups."""
    parser = argparse.ArgumentParser(description="Restberus Client CLI")
    parser.add_argument("--url", default="http://localhost:8000", help="Restberus Server URL")

    subparsers = parser.add_subparsers(dest="command", required=True)

    # health
    health_parser = subparsers.add_parser("health", help="Check server health")
    health_parser.set_defaults(func=_cmd_health)

    # commands
    register_commands(subparsers)

    return parser


async def async_main() -> int:
    """Parse CLI arguments and dispatch to the appropriate handler."""
    parser = _build_parser()
    args = parser.parse_args()

    logging.basicConfig(level=logging.ERROR)

    async with RestberusClient(base_url=args.url) as client:
        try:
            return await args.func(client, args)
        except RestberusClientError as e:
            logger.error(
                "Client error: %s (code: %s, status: %s)",
                e.message,
                e.error_code,
                e.status_code,
            )
            return 1
        except Exception as e:
            logger.error("Unexpected error: %s", e)
            return 1


def main() -> None:
    """Entrypoint for the CLI application."""
    sys.exit(asyncio.run(async_main()))


if __name__ == "__main__":
    main()
