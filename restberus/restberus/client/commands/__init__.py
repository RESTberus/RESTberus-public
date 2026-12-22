import argparse

from .cancel import cancel_experiment
from .cleanup import cleanup_experiment
from .delete import delete_experiment
from .merge import merge_experiments
from .report import generate_report
from .retry import retry_experiment
from .status import status_experiment
from .start import start_experiment
from .list import list_experiments

__all__ = [
    "register_commands",
]

def register_commands(subparsers: argparse._SubParsersAction) -> None:
    """Register all client commands directly."""
    # start
    start_parser = subparsers.add_parser("start", help="Start a new experiment")
    start_parser.add_argument("--name", required=True, help="Experiment name")
    start_parser.add_argument("--tools", required=True, help="Comma-separated list of tools")
    start_parser.add_argument(
        "--apis",
        required=True,
        help="Comma-separated API servers as system/chart (e.g. restcountries/restcountries), "
        "or system/* to expand all charts in a system",
    )
    start_parser.add_argument(
        "--interactions",
        type=int,
        default=10000,
        help="Interactions budget per run (run stops once this many are captured)",
    )
    start_parser.add_argument("--repetitions", type=int, default=1, help="Runs per combination")
    start_parser.add_argument(
        "--concurrency",
        type=int,
        default=2,
        dest="max_parallel_runs",
        help="Maximum parallel runs (concurrency limit)",
    )
    start_parser.add_argument(
        "--async",
        dest="fire_and_forget",
        action="store_true",
        help="Submit and return immediately without waiting for completion",
    )
    start_parser.add_argument(
        "--not-set-tool-seed",
        action="store_false",
        dest="set_tool_execution_seed",
        help="Do not set the tool execution seed for each run for reproducibility"
    )
    start_parser.set_defaults(func=start_experiment)

    # status
    status_parser = subparsers.add_parser("status", help="Get experiment status")
    status_parser.add_argument("experiment", help="Experiment ID or name")
    status_parser.add_argument(
        "--format", choices=["json", "table"], default="json", help="Output format"
    )
    status_parser.set_defaults(func=status_experiment)

    # list
    list_parser = subparsers.add_parser("list", help="List all experiments")
    list_parser.add_argument(
        "--format", choices=["json", "table"], default="json", help="Output format"
    )
    list_parser.set_defaults(func=list_experiments)

    # cancel
    cancel_parser = subparsers.add_parser("cancel", help="Cancel a running experiment")
    cancel_parser.add_argument("experiment", help="Experiment ID or name")
    cancel_parser.set_defaults(func=cancel_experiment)

    # delete
    delete_parser = subparsers.add_parser("delete", help="Delete an experiment and its data")
    delete_parser.add_argument("experiment_id", help="Experiment ID to delete (using name is unsupported)")
    delete_parser.set_defaults(func=delete_experiment)

    # cleanup
    cleanup_parser = subparsers.add_parser(
        "cleanup", help="Delete an experiment's runs that did not reach their interaction budget"
    )
    cleanup_parser.add_argument("experiment", help="Experiment ID or name")
    cleanup_parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Report which runs would be deleted without deleting them",
    )
    cleanup_parser.set_defaults(func=cleanup_experiment)

    # retry
    retry_parser = subparsers.add_parser(
        "retry", help="Re-run an experiment's runs that did not reach their interaction budget"
    )
    retry_parser.add_argument("experiment", help="Experiment ID or name")
    retry_parser.add_argument(
        "--async",
        dest="fire_and_forget",
        action="store_true",
        help="Submit and return immediately without waiting for completion",
    )
    retry_parser.set_defaults(func=retry_experiment)

    # merge
    merge_parser = subparsers.add_parser("merge", help="Merge multiple experiments into one")
    merge_parser.add_argument("target_id", help="Target Experiment ID")
    merge_parser.add_argument("source_ids", nargs="+", help="Source Experiment IDs to merge into target")
    merge_parser.set_defaults(func=merge_experiments)

    # report
    report_parser = subparsers.add_parser(
        "report", help="Export an experiment report directory (CSVs and graphs)"
    )
    report_parser.add_argument("experiment", help="Experiment ID or name")
    report_parser.add_argument(
        "--out",
        required=True,
        help="Output directory path (a subfolder will be created)",
    )
    report_parser.add_argument(
        "--normalize",
        default=False,
        action="store_true",
        help="Normalize AUC values to [0, 1] for each API",
    )
    report_parser.add_argument(
        "--svg",
        default=False,
        action="store_true",
        help="Export graphs in SVG format (default: PNG)",
    )
    report_parser.add_argument(
        "--force",
        default=False,
        action="store_true",
        help="Discard any existing report and regenerate it",
    )
    report_parser.set_defaults(func=generate_report)
