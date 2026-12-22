import asyncio
import logging

from kubernetes_asyncio import client as k8s_client

from restberus.server.config import Settings
from restberus.server.errors import ToolCrashError, ToolRunError, ToolTimeoutError
from restberus.server.tools.constants import JOB_BACKOFF_LIMIT_EXCEEDED_REASON
from restberus.server.tools.job_waiter import FinalLogPull, JobWaiter
from restberus.server.tools.models import ToolRunResourceNames
from restberus.server.tools.tool import Tool, ToolRunRequest
from restberus.server.tools.tool_loader import ToolLoader
from restberus.server.tools.tool_resource_manager import ToolResourceManager
from restberus.server.utils import generate_random_string

logger = logging.getLogger(__name__)

__all__ = ["ToolManager"]


class ToolManager:
    """Orchestrate testing tools as Kubernetes Jobs.

    Args:
        settings: Application settings.
        core_api: Shared Kubernetes CoreV1Api instance.
        batch_api: Shared Kubernetes BatchV1Api instance.
    """

    def __init__(
        self,
        settings: Settings,
        core_api: k8s_client.CoreV1Api,
        batch_api: k8s_client.BatchV1Api,
    ) -> None:
        self.settings = settings
        self._core = core_api
        self._batch = batch_api
        self._loader = ToolLoader(settings)
        self._resources = ToolResourceManager(settings, core_api, batch_api)
        self._waiter = JobWaiter(read_job=self._resources.read_job)

    async def _get_tool(self, tool_name: str) -> Tool:
        return await self._loader.load(tool_name)

    async def run_tool(
        self,
        request: ToolRunRequest,
        stop_event: asyncio.Event,
        final_log_pull: FinalLogPull | None = None,
    ) -> None:
        """Run tool as a Kubernetes Job till completion.

        Args:
            request: Tool run request containing the tool name, target URL, OpenAPI spec,
            stop_event: asyncio.Event to signal early termination.
            final_log_pull: Optional callback awaited before the Job is deleted, so the
                tool pod's logs can be pulled one last time.

        Raises:
            ToolRunError: If the tool job fails unexpectedly.
            ToolCrashError: If the tool job crashes repeatedly.
        """
        suffix = generate_random_string()
        job_name = f"tool-{request.tool}-{suffix}"
        namespace = request.namespace
        names = ToolRunResourceNames.for_job(
            job_name, has_dictionary=bool(request.dictionary_content)
        )

        logger.debug("Starting tool run for job %s", job_name)

        try:
            # Phase 1: Prepare resources (discover tool, create ConfigMaps)
            tool = await self._prepare_resources(names, namespace, request)
            logger.debug("Resources prepared for job %s", job_name)

            # Phase 2: Execute Job & wait
            await self._run_job_and_wait(
                names, namespace, request, tool, stop_event, final_log_pull
            )
            logger.debug("Job completed for job %s", job_name)
        except ToolTimeoutError:
            logger.info("Tool run timed out for job %s", job_name)
        except ToolRunError as exc:
            details = exc.details or {}
            if details.get("reason") == JOB_BACKOFF_LIMIT_EXCEEDED_REASON:
                raise ToolCrashError(
                    message=f"Tool {request.tool} crashed too many times against {request.target_url}.",
                    details=details,
                )
            else:
                logger.error("Tool run failed for job %s", job_name, exc_info=True)
                raise
        except Exception:
            logger.exception("Unexpected error during tool run for job %s", job_name, exc_info=True)
            raise
        finally:
            await self._resources.cleanup(names, namespace)

    async def _prepare_resources(
        self,
        names: ToolRunResourceNames,
        namespace: str,
        request: ToolRunRequest,
    ) -> Tool:
        """Discover the tool and create its OpenAPI/wrapper/(dictionary) ConfigMaps."""
        tool = await self._loader.load(request.tool)

        await self._resources.create_oas_config_map(
            names.oas_config_map, namespace, request.oas_content
        )

        wrapper_content = tool.wrapper_path.read_text()
        await self._resources.create_wrapper_config_map(
            names.wrapper_config_map, namespace, wrapper_content
        )

        if request.dictionary_content and names.dictionary_config_map is not None:
            await self._resources.create_dictionary_config_map(
                names.dictionary_config_map, namespace, request.dictionary_content
            )

        return tool

    async def _run_job_and_wait(
        self,
        names: ToolRunResourceNames,
        namespace: str,
        request: ToolRunRequest,
        tool: Tool,
        stop_event: asyncio.Event | None = None,
        final_log_pull: FinalLogPull | None = None,
    ) -> None:
        """Submit the Kubernetes Job and poll until completion."""
        logger.debug("Target URL: %s", request.target_url)

        await self._resources.create_job(request, tool, names, namespace)
        logger.debug("Kubernetes tool job submitted: %s", names.job)

        await self._waiter.wait(
            names.job,
            namespace,
            request.timeout_seconds if request.enforce_timeout else None,
            stop_event=stop_event,
            final_log_pull=final_log_pull,
        )
