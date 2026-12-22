import re
from datetime import datetime, timezone

from restberus.server.utils import generate_random_string

__all__ = [
    "generate_experiment_id",
    "generate_run_id",
    "generate_namespace_id",
    "to_dns_label",
]

SAFE_CHARS = re.compile(r"[^a-z0-9-]")
STRFMT = "%Y%m%d-%H%M%S"
NAMESPACE_MAX_LEN = 63
ID_MAX_LEN = 63


def generate_experiment_id() -> str:
    """Generate a unique experiment ID with a timestamp and random suffix."""
    timestamp = datetime.now(timezone.utc).strftime(STRFMT)
    return f"e-{timestamp}-{generate_random_string(8)}".lower()[:ID_MAX_LEN]


def generate_run_id(tool_name: str, chart_name: str, repetition: int) -> str:
    """Generate a run ID based on the experiment ID, tool, API, and repetition."""
    timestamp = datetime.now(timezone.utc).strftime(STRFMT)
    start = f"r-{tool_name}-{chart_name}-r{repetition}-"
    end = f"{timestamp}-{generate_random_string(8)}"
    return f"{start}{end}".lower()[:ID_MAX_LEN].rstrip("-")


def generate_namespace_id(
    tool_name: str, chart_name: str, repetition: int, namespace_prefix: str = "rb"
) -> str:
    """Generate a Kubernetes namespace name for a run."""
    rand_id = generate_random_string(6)
    middle = f"{tool_name[:12]}-{chart_name[:12]}-r{repetition}"
    namespace_id = f"{namespace_prefix}-{rand_id}-{middle}".lower()[:NAMESPACE_MAX_LEN]
    clean_namespace_id = SAFE_CHARS.sub("", namespace_id).replace("--", "-").strip("-")
    return clean_namespace_id


def to_dns_label(name: str, max_len: int) -> str:
    """Convert a string to a DNS-safe label."""
    clean = SAFE_CHARS.sub("-", name.lower())
    return clean[:max_len].strip("-")
