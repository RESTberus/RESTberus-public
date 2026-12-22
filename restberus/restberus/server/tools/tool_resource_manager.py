import logging
from collections.abc import Callable

from kubernetes_asyncio import client as k8s_client

from restberus.server.config import Settings
from restberus.server.tools.constants import MANAGED_BY_LABEL
from restberus.server.tools.job_manifest_builder import build_job_manifest
from restberus.server.tools.models import ToolRunResourceNames
from restberus.server.tools.tool import Tool, ToolRunRequest

logger = logging.getLogger(__name__)

__all__ = ["ToolResourceManager"]


class ToolResourceManager:
    """Create, read, and delete the k8s resources for a tool run."""

    def __init__(
        self,
        settings: Settings,
        core_api: k8s_client.CoreV1Api,
        batch_api: k8s_client.BatchV1Api,
    ) -> None:
        self._settings = settings
        self._core = core_api
        self._batch = batch_api

    async def _create_config_map(
        self, name: str, namespace: str, data_key: str, value: str
    ) -> None:
        """Create a ConfigMap with the managed-by label."""
        body = k8s_client.V1ConfigMap(
            metadata=k8s_client.V1ObjectMeta(
                name=name,
                namespace=namespace,
                labels={"app.kubernetes.io/managed-by": MANAGED_BY_LABEL},
            ),
            data={data_key: value},
        )
        await self._core.create_namespaced_config_map(namespace=namespace, body=body)

    async def create_oas_config_map(self, name: str, namespace: str, oas_content: str) -> None:
        """Create the ConfigMap holding the OpenAPI specification."""
        await self._create_config_map(name, namespace, "spec.json", oas_content)

    async def create_wrapper_config_map(self, name: str, namespace: str, script: str) -> None:
        """Create the ConfigMap holding the tool wrapper shell script."""
        await self._create_config_map(name, namespace, "run.sh", script)

    async def create_dictionary_config_map(
        self, name: str, namespace: str, dictionary_content: str
    ) -> None:
        """Create the ConfigMap holding the per-API parameter dictionary."""
        await self._create_config_map(name, namespace, "dictionary.json", dictionary_content)

    async def create_job(
        self,
        request: ToolRunRequest,
        tool: Tool,
        names: ToolRunResourceNames,
        namespace: str,
    ) -> None:
        """Build the Job manifest and submit it to Kubernetes.

        Args:
            request: The tool run request with all parameters.
            tool: The loaded Tool object with configuration.
            names: The generated resource names for this tool run.
            namespace: The Kubernetes namespace to create the Job in.
        """
        manifest = build_job_manifest(request, tool, names, namespace)
        await self._batch.create_namespaced_job(namespace=namespace, body=manifest)

    async def read_job(self, job_name: str, namespace: str) -> k8s_client.V1Job:
        """Read the current Job status.

        Args:
            job_name: Name of the Job to read.
            namespace: Namespace where the Job is running.

        Raises:
            ApiException: If the Job is not found or another API error occurs.
        """
        return await self._batch.read_namespaced_job(
            name=job_name,
            namespace=namespace,
        )

    async def cleanup(self, names: ToolRunResourceNames, namespace: str) -> None:
        """Delete the Job and its associated ConfigMaps.

        Args:
            names: The resource names to delete.
            namespace: The Kubernetes namespace where the resources exist.
        """
        to_delete: list[tuple[str, str, Callable]] = [
            ("Job", names.job, self._delete_job),
            ("ConfigMap", names.oas_config_map, self._delete_config_map),
            ("ConfigMap", names.wrapper_config_map, self._delete_config_map),
        ]
        if names.dictionary_config_map:
            to_delete.append(("ConfigMap", names.dictionary_config_map, self._delete_config_map))

        for kind, name, delete_fn in to_delete:
            try:
                await delete_fn(name, namespace)  # type: ignore[operator]
                logger.debug("Deleted %s %s/%s", kind, namespace, name)
            except Exception:
                logger.warning("Could not delete %s %s/%s", kind, namespace, name)

    async def _delete_job(self, job_name: str, namespace: str) -> None:
        await self._batch.delete_namespaced_job(
            name=job_name,
            namespace=namespace,
            body=k8s_client.V1DeleteOptions(propagation_policy="Foreground"),
        )

    async def _delete_config_map(self, cm_name: str, namespace: str) -> None:
        await self._core.delete_namespaced_config_map(
            name=cm_name,
            namespace=namespace,
        )
