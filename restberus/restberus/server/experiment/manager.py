"""Thin facade combining the execution and reporting halves of the experiment module."""

from .context import ExperimentContext
from .execution import ExperimentExecutor
from .reporting import ExperimentReporter

__all__ = [
    "ExperimentManager",
]


class ExperimentManager:
    """Holds the executor and reporter, wired from a single shared context."""

    def __init__(self, ctx: ExperimentContext) -> None:
        self.ctx = ctx
        self.executor = ExperimentExecutor(ctx)
        self.reporter = ExperimentReporter(ctx)

    async def shutdown(self) -> None:
        """Graceful shutdown: only the executor owns running work."""
        await self.executor.shutdown()
