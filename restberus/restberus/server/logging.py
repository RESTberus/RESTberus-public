"""Logging configuration and context propagation for restberus."""

import logging
import logging.handlers
from contextlib import contextmanager
from contextvars import ContextVar, Token
from datetime import datetime
from pathlib import Path
from typing import Iterator

__all__ = [
    "setup_restberus_logging",
    "experiment_id_var",
    "run_id_var",
    "ContextFilter",
    "bind",
    "RESTBERUS_LOG_FORMAT",
    "ContextFormatter",
]

# Context variables for tracking experiment and run boundaries
experiment_id_var: ContextVar[str | None] = ContextVar("experiment_id", default=None)
run_id_var: ContextVar[str | None] = ContextVar("run_id", default=None)


class ContextFilter(logging.Filter):
    """Inject experiment/run context into every log record.

    Sets ``record._ctx`` to a string like ``" [exp=abc][run=xyz]"`` when
    context is bound, or ``""`` when nothing is set.  Individual fields
    ``record.experiment_id`` and ``record.run_id`` are also populated
    (empty string when unset) so formatters can reference them directly.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        """Filter the log record and inject context attributes."""
        exp = experiment_id_var.get(None) or ""
        run = run_id_var.get(None) or ""

        record.experiment_id = exp  # type: ignore[attr-defined]
        record.run_id = run  # type: ignore[attr-defined]

        parts: list[str] = []
        if exp:
            parts.append(f"[exp={exp}]")
        if run:
            parts.append(f"[run={run}]")

        record._ctx = (" " + "".join(parts)) if parts else ""  # type: ignore[attr-defined]
        return True


@contextmanager
def bind(
    *,
    experiment_id: str | None = None,
    run_id: str | None = None,
) -> Iterator[None]:
    """Bind logging context variables for the duration of a block.

    Usage::

        with bind(experiment_id="exp-123", run_id="run-456"):
            logger.info("Processing")  # logs will include [exp=exp-123][run=run-456]
    """
    tokens: list[tuple[ContextVar, Token]] = []
    if experiment_id is not None:
        tokens.append((experiment_id_var, experiment_id_var.set(experiment_id)))
    if run_id is not None:
        tokens.append((run_id_var, run_id_var.set(run_id)))
    try:
        yield
    finally:
        for var, token in tokens:
            var.reset(token)


RESTBERUS_LOG_FORMAT = "[%(asctime)s] [%(levelname)s] %(name)s%(_ctx)s - %(funcName)s: %(message)s"
RESTBERUS_DATE_FORMAT = "%H:%M:%S"


class ContextFormatter(logging.Formatter):
    """Formatter that guarantees context fields exist on every record.

    Even if a record bypasses ``ContextFilter`` (e.g. from a third-party
    library or a handler attached at a different level), the formatter
    will inject safe defaults so ``%(experiment_id)s``, ``%(run_id)s``,
    and ``%(_ctx)s`` never raise ``KeyError``.
    """

    def format(self, record: logging.LogRecord) -> str:
        """Format the log record, ensuring context fields are safely populated."""
        if not hasattr(record, "_ctx"):
            record._ctx = ""  # type: ignore[attr-defined]
        if not hasattr(record, "experiment_id"):
            record.experiment_id = ""  # type: ignore[attr-defined]
        if not hasattr(record, "run_id"):
            record.run_id = ""  # type: ignore[attr-defined]
        return super().format(record)


def setup_restberus_logging(
    log_level: str = "INFO",
    logs_directory: Path = Path("logs/"),
    max_bytes: int = 10 * 1024 * 1024,
    backup_count: int = 5,
) -> None:
    """Configure logging for restberus."""
    level = logging.getLevelNamesMapping().get(log_level.upper(), logging.INFO)
    current_date = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")

    logs_directory.mkdir(parents=True, exist_ok=True)

    logger = logging.getLogger("restberus")

    file_handler = logging.handlers.RotatingFileHandler(
        logs_directory / f"restberus_{current_date}.log",
        encoding="utf-8",
        maxBytes=max_bytes,
        backupCount=backup_count,
    )
    file_handler_buffer = logging.handlers.MemoryHandler(
        capacity=1000, flushLevel=logging.WARNING, target=file_handler
    )
    stream_handler = logging.StreamHandler()

    ctx_filter = ContextFilter()
    formatter = ContextFormatter(fmt=RESTBERUS_LOG_FORMAT, datefmt=RESTBERUS_DATE_FORMAT)

    file_handler.setFormatter(formatter)
    file_handler.addFilter(ctx_filter)
    stream_handler.setFormatter(formatter)
    stream_handler.addFilter(ctx_filter)

    logger.setLevel(level)
    logger.addHandler(file_handler_buffer)
    logger.addHandler(stream_handler)
