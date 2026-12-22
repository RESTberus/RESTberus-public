import json
from pathlib import Path
from typing import Any

from restberus.server.config import Settings
from restberus.server.errors import ToolRunError
from restberus.server.tools.tool import Tool, ToolRuntimeResources

__all__ = ["ToolLoader"]


class ToolLoader:
    """Load available tools from disk."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._tools: dict[str, Tool] = {}

    @staticmethod
    def read_tool_config(tool_dir: Path, tool_name: str) -> dict[str, Any]:
        """Read and parse a tool's ``config.json``.

        Raises:
            ToolRunError: If the tool directory or configuration file is missing or invalid.
        """
        if not tool_dir.is_dir():
            raise ToolRunError(
                f"Tool directory not found: {tool_dir}",
                details={"tool": tool_name},
            )

        config_path = tool_dir / "config.json"

        if not config_path.is_file():
            raise ToolRunError(
                f"Tool config missing: {config_path}",
                details={"tool": tool_name},
            )

        try:
            with config_path.open(encoding="utf-8") as f:
                config = json.load(f)
        except json.JSONDecodeError as e:
            raise ToolRunError(
                f"Invalid tool config at {config_path}: {e}",
                details={"tool": tool_name},
            )

        return config

    async def load(self, tool_name: str) -> Tool:
        """Load a tool from disk (cached).

        Raises:
            ToolRunError: If the tool directory or required files are missing.
        """
        if tool_name in self._tools:
            return self._tools[tool_name]

        tool_dir = self._settings.tool_executables_path / str(tool_name)
        config = self.read_tool_config(tool_dir, tool_name)

        image = config.get("image")
        if not isinstance(image, str) or not image.strip():
            raise ToolRunError(
                "Image not specified in tool config",
                details={"tool": tool_name},
            )

        wrapper_value = config.get("wrapper", "wrapper.sh")
        if not isinstance(wrapper_value, str) or not wrapper_value.strip():
            wrapper_value = "wrapper.sh"

        wrapper_path = tool_dir / wrapper_value
        if not wrapper_path.is_file():
            raise ToolRunError(
                f"Tool wrapper missing: {wrapper_path}",
                details={"tool": tool_name},
            )

        env = self._read_env(config, tool_name)

        runtime_resources = ToolRuntimeResources(
            cpu_limit=self._settings.tool_default_cpu_limit,
            cpu_request=self._settings.tool_default_cpu_request,
            memory_limit=self._settings.tool_default_memory_limit,
            memory_request=self._settings.tool_default_memory_request,
        )

        tool = Tool(
            name=tool_name,
            image=image,
            dir=tool_dir,
            wrapper_path=wrapper_path,
            runtime_resources=runtime_resources,
            env=env,
        )
        self._tools[tool_name] = tool
        return tool

    @staticmethod
    def _read_env(config: dict[str, Any], tool_name: str) -> dict[str, str]:
        """Read the optional ``env`` mapping of static environment variables.

        Raises:
            ToolRunError: If ``env`` is not a mapping of strings to strings.
        """
        env = config.get("env")
        if env is None:
            return {}

        if not isinstance(env, dict):
            raise ToolRunError(
                "Tool config 'env' must be an object",
                details={"tool": tool_name},
            )

        for key, value in env.items():
            if not isinstance(value, str):
                raise ToolRunError(
                    f"Tool config 'env' value for '{key}' must be a string",
                    details={"tool": tool_name},
                )

        return dict(env)
