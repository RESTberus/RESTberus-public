"""Shared output formatting helpers for the CLI."""

from typing import Any


def format_table(headers: list[str], rows: list[list[Any]]) -> str:
    """Format data as a simple text table."""
    if not rows:
        return "No data available."

    # Calculate column widths
    widths = [len(h) for h in headers]
    for row in rows:
        for i, val in enumerate(row):
            widths[i] = max(widths[i], len(str(val)))

    # Build format string
    fmt = " | ".join(f"{{:<{w}}}" for w in widths)

    # Build table
    lines = [fmt.format(*headers)]
    lines.append("-+-".join("-" * w for w in widths))
    for row in rows:
        lines.append(fmt.format(*row))

    return "\n".join(lines)
