import argparse
import time
from collections.abc import Callable
from pathlib import Path

from restberus.client.client import RestberusClient
from restberus.client.report.report import format_aggregate_report_csv, format_report_csv

# Plotting pulls in pandas/seaborn/matplotlib, shipped only with the optional
# "graphs" extra. Stay importable (and CSV export usable) without it.
generate_graphs: Callable[..., None] | None
try:
    from restberus.client.report.plots import generate_graphs as _generate_graphs
except ModuleNotFoundError:
    generate_graphs = None
else:
    generate_graphs = _generate_graphs

__all__ = [
    "generate_report",
]


async def generate_report(client: RestberusClient, args: argparse.Namespace) -> int:
    """Export an experiment report directory with CSVs and comparison graphs."""
    print("Requesting report generation")

    def _on_progress(resp) -> None:
        print(f"\r  report status: {resp.status}", end="")

    start_time = time.time()
    result = await client.wait_for_report(
        args.experiment, args.normalize, force=args.force, on_progress=_on_progress
    )
    end_time = time.time()

    date_str = time.strftime("%Y-%m-%d")
    report_dir = Path(args.out) / f"{date_str}_restberus_{result.name}"
    report_dir.mkdir(parents=True, exist_ok=True)

    report_csv = format_report_csv(result)
    aggregate_csv = format_aggregate_report_csv(result)

    print(f"\nReport generated in {end_time - start_time:.2f} seconds.")
    print(
        f"Exporting report for {result.total_valid_runs}/{result.total_runs} runs to {report_dir}..."
    )

    data_path = report_dir / "data.csv"
    with open(data_path, "w", encoding="utf-8", newline="") as f:
        f.write(report_csv)

    if aggregate_csv:
        aggregate_path = report_dir / "aggregate.csv"
        with open(aggregate_path, "w", encoding="utf-8", newline="") as f:
            f.write(aggregate_csv)

    if generate_graphs is None:
        print(
            "Skipping comparison graphs: install 'restberus[graphs]' "
            "(pandas/seaborn/matplotlib) to enable plotting."
        )
    else:
        print("Generating comparison graphs...")
        generate_graphs(report_dir, result, as_svg=args.svg)

    return 0
