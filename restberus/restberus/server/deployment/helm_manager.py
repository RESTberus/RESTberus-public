import asyncio
import logging
import os
import shlex
from pathlib import Path

from restberus.common.models.base import APIId
from restberus.server.config import Settings
from restberus.server.deployment.deployment_config import DeploymentConfig
from restberus.server.deployment.helm import HelmResult
from restberus.server.errors import ExperimentNotFoundError, HelmError

logger = logging.getLogger(__name__)


class HelmManager:
    """Manage Helm releases via CLI subprocess calls."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

        self._deployment_config_cache: dict[tuple[str, str], DeploymentConfig] = {}

    def list_available_charts(self, system_name: str) -> list[APIId]:
        """List all charts available in the given system's charts directory.

        Only directories containing a deployment-config.json are considered.
        """
        charts_root = self.settings.helm_base_path / system_name / "charts"
        if not charts_root.is_dir():
            return []

        charts = []
        for chart_dir in sorted(charts_root.iterdir()):
            if chart_dir.is_dir() and (chart_dir / "deployment-config.json").is_file():
                charts.append(APIId(system=system_name, chart=chart_dir.name))
        return charts

    def _get_chart_path(self, system: str, chart_name: str) -> Path:
        charts_root = self.settings.helm_base_path / str(system) / "charts"
        return charts_root / chart_name

    def get_deployment_config(self, system_name: str, chart_name: str) -> DeploymentConfig:
        """Retrieve the deployment configuration for a specific chart.

        This looks for the deployment-config.json file in the chart's directory.
        """
        cache_key = (system_name, chart_name)
        if cache_key in self._deployment_config_cache:
            return self._deployment_config_cache[cache_key]

        full_chart_path = self._get_chart_path(system_name, chart_name)
        try:
            config = DeploymentConfig.from_config_file(full_chart_path)
        except FileNotFoundError as exc:
            raise ExperimentNotFoundError(
                f"No deployment config found for chart '{chart_name}' in system '{system_name}'",
                details={"system_name": str(system_name), "chart_name": chart_name},
            ) from exc
        self._deployment_config_cache[cache_key] = config
        return config

    def _build_install_cmd(
        self,
        release_name: str,
        chart_path: Path,
        namespace: str,
        timeout: int,
        helm_values: dict[str, str] | None,
    ) -> list[str]:

        cmd = [
            self.settings.helm_binary,
            "upgrade",
            "--install",
            release_name,
            str(chart_path),
            "--namespace",
            namespace,
            "--create-namespace",
            "--wait",
            "--timeout",
            f"{timeout}s",
        ]

        if helm_values:
            for k, v in helm_values.items():
                cmd.extend(["--set", f"{k}={v}"])

        return cmd

    async def deploy_chart(
        self,
        system_name: str,
        chart_name: str,
        namespace: str,
        *,
        timeout_seconds: int | None = None,
        helm_values: dict[str, str] | None = None,
    ) -> HelmResult:
        """Run ``helm upgrade --install`` for the given chart.

        Raises ``HelmError`` on failure.
        """
        full_chart_path = self._get_chart_path(system_name, chart_name)

        timeout = timeout_seconds or self.settings.deployment_timeout_seconds
        cmd = self._build_install_cmd(
            release_name=chart_name,
            chart_path=full_chart_path,
            namespace=namespace,
            timeout=timeout,
            helm_values=helm_values,
        )

        logger.debug("Starting helm deploy of %s into %s", chart_name, namespace)

        result = await self._run(cmd)
        if not result.success:
            logger.error("Helm command %s failed with rc %d", result.command, result.return_code)
            logger.error("STDOUT: %s", result.stdout)
            logger.error("STDERR: %s", result.stderr)
            raise HelmError(
                f"helm upgrade --install failed (rc={result.return_code}): {result.stderr.strip()}",
                details={
                    "command": result.command,
                    "stderr": result.stderr,
                    "stdout": result.stdout,
                    "system_name": system_name,
                    "chart_name": chart_name,
                    "namespace": namespace,
                },
            )
        logger.debug("Deployed helm chart %s into %s", chart_name, namespace)
        return result

    async def list_charts(self, namespace: str) -> list[str]:
        """List the names of all charts deployed in a namespace."""
        cmd = [
            self.settings.helm_binary,
            "list",
            "--namespace",
            namespace,
            "--short",
        ]
        result = await self._run(cmd)
        if not result.success:
            logger.error("Failed to list charts in namespace %s: %s", namespace, result.stderr)
            raise HelmError(
                f"helm list failed: {result.stderr.strip()}",
                details={
                    "command": result.command,
                    "stderr": result.stderr,
                    "namespace": namespace,
                },
            )

        return [line.strip() for line in result.stdout.splitlines() if line.strip()]

    async def _run(self, cmd: list[str]) -> HelmResult:
        cmd_str = shlex.join(cmd)
        logger.debug("Running: %s", cmd_str)

        env = dict(os.environ)

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )

        try:
            stdout_bytes, stderr_bytes = await proc.communicate()
        except asyncio.CancelledError:
            logger.warning("Helm command cancelled: %s. Terminating subprocess...", cmd_str)
            try:
                proc.terminate()
                # Give it a moment to terminate gracefully, then kill if needed
                await asyncio.wait_for(proc.wait(), timeout=5.0)
            except asyncio.TimeoutError, Exception:
                logger.warning("Subprocess did not terminate, killing: %s", cmd_str)
                proc.kill()
                await proc.wait()
            raise

        return HelmResult(
            return_code=proc.returncode or 0,
            stdout=stdout_bytes.decode(),
            stderr=stderr_bytes.decode(),
            command=cmd_str,
        )
