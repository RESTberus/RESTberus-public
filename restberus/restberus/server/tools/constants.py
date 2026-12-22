from typing import Final

__all__ = [
    "MANAGED_BY_LABEL",
    "HARD_DEADLINE_BUFFER_SECONDS",
    "JOB_DEADLINE_EXCEEDED_REASON",
    "JOB_BACKOFF_LIMIT_EXCEEDED_REASON",
    "JOB_POLL_INTERVAL_SECONDS",
    "LIFETIME_SECONDS",
]

MANAGED_BY_LABEL: Final[str] = "restberus"

# Extra seconds added on top of the tool's own budget before Kubernetes force-kills the Job
HARD_DEADLINE_BUFFER_SECONDS: Final = 60

# Kubernetes errors
JOB_DEADLINE_EXCEEDED_REASON: Final = "DeadlineExceeded"
JOB_BACKOFF_LIMIT_EXCEEDED_REASON: Final = "BackoffLimitExceeded"

JOB_POLL_INTERVAL_SECONDS: Final = 5

# Lifetime for finished Jobs before Kubernetes garbage collects them (in seconds)
LIFETIME_SECONDS: Final[int] = 300
