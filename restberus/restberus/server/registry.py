"""Filesystem-backed registry of available tools and target systems.

Built once at server startup so the API layer can validate requests without a
hardcoded enum. Adding a new tool or system is therefore "drop a directory and
restart" - no code change required.
"""

from dataclasses import dataclass

from restberus.server.config import Settings

__all__ = ["ServiceRegistry"]


@dataclass(frozen=True, slots=True)
class ServiceRegistry:
    """Snapshot of the tools and systems discovered on disk at startup."""

    tools: frozenset[str]
    systems: frozenset[str]

    def has_tool(self, name: str) -> bool:
        """Whether ``name`` is a known tool."""
        return name in self.tools

    def has_system(self, name: str) -> bool:
        """Whether ``name`` is a known target system."""
        return name in self.systems

    @classmethod
    def from_filesystem(cls, settings: Settings) -> "ServiceRegistry":
        """Scan the tools and helm directories to build the registry.

        A tool is a directory under ``tool_executables_path`` containing a
        ``config.json`` (the precondition ``ToolLoader`` enforces). A system is a
        directory under ``helm_base_path`` containing a ``charts/`` subdirectory
        (the deployable source of truth; chart-level validity is still checked at
        experiment start).
        """
        tools = cls._scan(settings.tool_executables_path, lambda d: (d / "config.json").is_file())
        systems = cls._scan(settings.helm_base_path, lambda d: (d / "charts").is_dir())
        return cls(tools=tools, systems=systems)

    @staticmethod
    def _scan(root, predicate) -> frozenset[str]:
        if not root.is_dir():
            return frozenset()
        return frozenset(d.name for d in root.iterdir() if d.is_dir() and predicate(d))
