"""Manager for orchestrating a single run's lifecycle."""

import asyncio
import logging
import random
import time

from restberus.common.models.enums import RunStatus
from restberus.server.config import Settings
from restberus.server.deployment.helm_manager import HelmManager
from restberus.server.deployment.k8s_waiter import K8sWaiter
from restberus.server.errors import (
    DeploymentTimeoutError,
    HelmError,
    RunError,
    ToolCrashError,
)
from restberus.server.logging import bind
from restberus.server.persistence.experiment_run_repository import ExperimentRunRepository
from restberus.server.persistence.telemetry_repository import TelemetryRepository
from restberus.server.run.run import Run
from restberus.server.telemetry.code_coverage.code_coverage_collector import (
    COVERAGE_PROVIDER_LABEL,
    CodeCoverageCollector,
    CoverageTarget,
)
from restberus.server.telemetry.pod_log_collector import (
    PodLogCollector,
    PodLogCursor,
    sanitize_log_name,
)
from restberus.server.telemetry.telemetry import TrafficCursor
from restberus.server.telemetry.trace_collector import TraceCollector
from restberus.server.telemetry.traffic_log_collector import TrafficLogCollector
from restberus.server.tools import ToolManager
from restberus.server.tools.open_api_manager import OpenAPISpecificationManager
from restberus.server.tools.tool import ToolRunRequest

from .run_utils import resolve_target_url, select_endpoint

__all__ = ["RunManager"]

logger = logging.getLogger(__name__)


class RunManager:
    """Manages the execution lifecycle of a single run."""

    def __init__(
        self,
        settings: Settings,
        run: Run,
        helm_manager: HelmManager,
        k8s_waiter: K8sWaiter,
        tool_manager: ToolManager,
        code_coverage_collector: CodeCoverageCollector,
        traffic_log_collector: TrafficLogCollector,
        trace_collector: TraceCollector,
        pod_log_collector: PodLogCollector,
        api_manager: OpenAPISpecificationManager,
        telemetry_repo: TelemetryRepository,
        experiment_run_repo: ExperimentRunRepository,
    ):
        self._settings = settings
        self._run = run
        self._helm_manager = helm_manager
        self._k8s_waiter = k8s_waiter
        self._tool_manager = tool_manager
        self._code_coverage_collector = code_coverage_collector
        self._traffic_log_collector = traffic_log_collector
        self._trace_collector = trace_collector
        self._pod_log_collector = pod_log_collector
        self._api_manager = api_manager
        self._telemetry_repo = telemetry_repo
        self._experiment_run_repo = experiment_run_repo

        # Capture-drain cursor for the traffic proxy pod
        self._traffic_cursor: TrafficCursor | None = None

        # Per-container pod-log cursors and the run's log output directory
        self._pod_log_cursors: dict[str, PodLogCursor] = {}
        self._pod_log_dir = (
            settings.pod_logs_dir
            / sanitize_log_name(str(run.experiment_id))
            / sanitize_log_name(str(run.id))
        )

        # Set by the periodic traffic-drain loop once the interaction budget is reached
        self._stop_event = asyncio.Event()

        # Discovered and validated by the coverage preflight, before the tool runs
        self._coverage_targets: list[CoverageTarget] = []

        self._code_coverage_sample_interval = 60 / (settings.coverage_samples_per_minute * 2)

    def _generate_labels(self) -> dict:
        return {
            "app.kubernetes.io/managed-by": "restberus",
            "restberus/experiment-id": str(self._run.experiment_id),
            "restberus/run-id": str(self._run.id),
            "istio-injection": "enabled",
        }

    async def run(self):
        """Execute the run.

        After a clean execution, a fast count-only validation decides whether the run
        collected enough telemetry to be usable; if not, the run is marked failed so the
        executor can retry it.
        """
        with bind(experiment_id=self._run.experiment_id, run_id=self._run.id):
            pod_log_task = self._launch_pod_log_task()
            try:
                await self._execute_run()
            except asyncio.CancelledError:
                self._run.add_error("Run cancelled")
                raise
            except DeploymentTimeoutError as exc:
                self._run.add_error("Run deployment timeout")
                logger.error("Run deployment timed out, details: %s", exc.details)
            except Exception as e:
                self._run.add_error(str(e))
                logger.exception("Run failed: %s", e)
            finally:
                self._run.ended_at = int(time.time())
                await self._flag_sut_restarts()
                self._run.status = RunStatus.FAILED if self._run.errors else RunStatus.COMPLETED
                await self._experiment_run_repo.save_run(self._run)
                await self._stop_pod_log_task(pod_log_task)
                await self.cleanup_namespace()

    async def _flag_sut_restarts(self) -> None:
        """Fail the run if any SUT application container restarted while it ran.

        A container restart resets the in-memory coverage counters to zero, so the
        coverage collected for this run can no longer be trusted.
        """
        try:
            restarted = await self._k8s_waiter.get_restarted_app_containers(
                self._run.namespace, label_selector=COVERAGE_PROVIDER_LABEL
            )
            for pod_name, container_name, count in restarted:
                self._run.add_error(
                    f"SUT container '{container_name}' in pod '{pod_name}' restarted "
                    f"{count} time(s) during the run; code coverage may be unreliable"
                )
        except Exception as e:
            logger.warning("Could not check for SUT container restarts: %s", e)

    async def cleanup_namespace(self) -> None:
        """Delete the run namespace, logging any errors without raising."""
        try:
            await self._k8s_waiter.delete_namespace(self._run.namespace)
        except Exception as e:
            logger.warning("Cleanup failed: %s", e)

    def _launch_pod_log_task(self) -> asyncio.Task[None] | None:
        """Start periodic pod log collection so SUT logs are captured from deploy onward.

        Unlike code coverage and telemetry, pod log collection must span the whole run
        lifecycle (including a failed/expired deployment), so it lives at the ``run()``
        level rather than inside ``_execute_run``.
        """
        if not self._settings.pod_logs_enabled:
            return None
        return asyncio.create_task(self._launch_periodic_pod_log_collection())

    async def _stop_pod_log_task(self, pod_log_task: asyncio.Task[None] | None) -> None:
        """Cancel the periodic pod log task, then pull one final batch of SUT logs.

        The final pull runs before the namespace is deleted so even runs that failed
        during deployment keep their SUT pod logs.
        """
        if pod_log_task is None:
            return
        pod_log_task.cancel()
        await asyncio.gather(pod_log_task, return_exceptions=True)
        await self._collect_pod_logs_once()

    async def _start_run(self) -> tuple[str, str, str | None]:
        """Deploy API server and retrieve endpoints and OpenAPI specification."""
        logger.info(
            "Starting run (tool=%s, api=%s)",
            self._run.tool_name,
            self._run.api_id,
        )
        self._run.status = RunStatus.DEPLOYING
        self._run.started_at = int(time.time())
        await self._experiment_run_repo.save_run(self._run)

        await self._deploy_api_server()
        await asyncio.sleep(5)  # Short buffer to ensure stability
        target_url = await self._resolve_endpoint()

        # Fail before any tool time is spent if a pod cannot report coverage: it would
        # otherwise contribute nothing but zeros and the run would still look successful.
        if self._settings.coverage_enabled:
            self._coverage_targets = await self._code_coverage_collector.preflight(
                self._run.namespace
            )

        spec_str = await self._api_manager.get_raw_oas(
            self._run.system_name, self._run.deployment_config.api.service_name
        )
        dictionary_content = await self._api_manager.get_raw_dictionary(
            self._run.system_name, self._run.deployment_config.api.service_name
        )
        return target_url, spec_str, dictionary_content

    def _launch_telemetry_tasks(
        self, start_time: float, trace_last_collection_time: list[float]
    ) -> tuple[
        asyncio.Task[None],
        asyncio.Task[None],
        asyncio.Task[None] | None,
    ]:
        """Launch background tasks for periodic code coverage, telemetry, and tracing."""
        code_coverage_task = asyncio.create_task(self._launch_periodic_code_coverage_collection())
        telemetry_task = asyncio.create_task(self._launch_periodic_telemetry_collection())
        trace_task: asyncio.Task[None] | None = None

        if self._run.deployment_config.enable_tracing:
            trace_task = asyncio.create_task(
                self._launch_periodic_trace_collection(start_time, trace_last_collection_time)
            )
        return code_coverage_task, telemetry_task, trace_task

    async def _stop_telemetry_tasks(
        self,
        code_coverage_task: asyncio.Task[None],
        telemetry_task: asyncio.Task[None],
        trace_task: asyncio.Task[None] | None,
    ) -> None:
        """Cancel periodic coverage/telemetry tasks and perform a final traffic drain."""
        telemetry_task.cancel()
        code_coverage_task.cancel()
        tasks = [telemetry_task, code_coverage_task]
        await asyncio.gather(*tasks, return_exceptions=True)

        # Final pull of telemetry to capture anything remaining in the buffer
        try:
            await self._collect_telemetry(self._run.deployment_config.api.service_name)
        except Exception as e:
            logger.warning("Final traffic drain failed: %s", e)

        if trace_task is not None:
            trace_task.cancel()
            await trace_task

    async def _execute_run(self) -> None:
        target_url, spec_str, dictionary_content = await self._start_run()

        self._run.status = RunStatus.RUNNING_TOOL
        await self._experiment_run_repo.save_run(self._run)
        start_time = time.time()
        trace_last_collection_time: list[float] = [start_time]

        code_coverage_task, telemetry_task, trace_task = self._launch_telemetry_tasks(
            start_time, trace_last_collection_time
        )

        try:
            await self._run_tool(
                target_url,
                spec_str,
                dictionary_content,
            )
        except ToolCrashError as exc:
            logger.error(
                "Tool %s crashed repeatedly against %s",
                self._run.tool_name,
                self._run.deployment_config.api.service_name,
            )
            self._run.add_error(f"Tool crashed repeatedly: {exc}")
        except Exception as exc:
            logger.error("Tool execution encountered an error: %s", exc)
            self._run.add_error(f"Tool execution error: {exc}")

        end_time = time.time()
        duration_seconds = int(end_time - start_time)
        logger.info("Tool execution took %ds", duration_seconds)

        await self._stop_telemetry_tasks(
            code_coverage_task, telemetry_task, trace_task
        )

    async def _deploy_api_server(self):
        """Set up the namespace and deploy the API server chart."""
        labels = self._generate_labels()
        await self._k8s_waiter.create_namespace(self._run.namespace, labels)
        # Disable Istio mTLS for this experiment namespace so un-injected tool pods can reach injected services
        try:
            await self._k8s_waiter.disable_namespace_mtls(self._run.namespace)
        except Exception as e:
            logger.warning("Failed to disable namespace mTLS: %s", e)

        api_config = self._run.deployment_config.api
        auth = self._run.deployment_config.auth
        effective_port = self._effective_endpoint_port()

        # Traffic capture is always on for the target service.
        helm_values = {
            "global.istio.targetService": api_config.service_name,
            "global.istio.captureProxyPort": str(self._settings.capture_proxy_port),
            "global.istio.captureDrainPort": str(self._settings.capture_drain_port),
            "global.istio.captureMaxBufferRecords": str(self._settings.capture_max_buffer_records),
            "global.istio.captureMaxBodyBytes": str(self._settings.capture_max_body_bytes),
            "global.istio.captureInjectTrace": (
                "true" if self._run.deployment_config.enable_tracing else "false"
            ),
        }

        if auth:
            helm_values["global.auth.enabled"] = "true"
            helm_values["global.auth.targetService"] = api_config.service_name
            helm_values["global.auth.apiPort"] = str(api_config.port)
            helm_values["global.auth.image"] = auth.image
            helm_values["global.auth.scriptPath"] = auth.script_path

        try:
            await self._helm_manager.deploy_chart(
                system_name=self._run.system_name,
                chart_name=self._run.chart_name,
                namespace=self._run.namespace,
                helm_values=helm_values,
            )
        except HelmError as e:
            if "context deadline exceeded" in str(
                e
            ) or "timed out waiting for the condition" in str(e):
                raise DeploymentTimeoutError(
                    "Helm deployment timed out",
                    details={"namespace": self._run.namespace, "error": str(e)},
                )
            raise
        await self._k8s_waiter.wait_until_ready(self._run.namespace)

        endpoints = await self._k8s_waiter.discover_service_endpoints(self._run.namespace)
        # When auth is on, tools reach the API through the proxy port, so probe that.
        svc = select_endpoint(endpoints, api_config.service_name, effective_port)
        if svc is None:
            # If we can't discover the exact service, log a strong warning but attempt to continue
            # as _resolve_endpoint will fail eventually if it's truly missing.
            logger.warning(
                "Could not discover service endpoint for %s:%d; skipping HTTP readiness probe",
                api_config.service_name,
                effective_port,
            )
            return

        await self._k8s_waiter.wait_for_http_readiness(
            namespace=self._run.namespace,
            service_name=svc.service_name,
            port=svc.port,
            path=api_config.readiness_path or api_config.base_path,
            timeout_seconds=self._settings.api_startup_wait_time_seconds,
            poll_seconds=self._settings.readiness_poll_seconds,
        )

    def _effective_endpoint_port(self) -> int:
        """Port the tool should target.

        A single in-pod mitmproxy fronts the API on the capture proxy port for
        both auth and capture (see _microservice.tpl). Capture is always on for
        the target service, so the tool always targets the capture proxy port.
        """
        return self._settings.capture_proxy_port

    async def _resolve_endpoint(self) -> str:
        """Discover the target URL.

        Returns:
            The resolved target URL.
        """
        endpoints = await self._k8s_waiter.discover_service_endpoints(self._run.namespace)
        api_config = self._run.deployment_config.api
        # When auth/capture is on, a proxy port fronts the API; resolve against it.
        effective_port = self._effective_endpoint_port()
        target_url = resolve_target_url(
            endpoints, api_config.service_name, effective_port, api_config.base_path
        )

        if target_url is None:
            raise RunError(
                f"Could not resolve service endpoint for {api_config.service_name} on port {effective_port} in {self._run.namespace}",
                details={
                    "expected_service": api_config.service_name,
                    "expected_port": effective_port,
                    "namespace": self._run.namespace,
                    "discovered_endpoints": [f"{e.service_name}:{e.port}" for e in endpoints],
                },
            )
        logger.debug(
            "Resolved target URL: %s (service=%s, port=%d)",
            target_url,
            api_config.service_name,
            effective_port,
        )
        return target_url

    async def _run_tool(
        self,
        target_url: str,
        spec: str,
        dictionary_content: str | None,
    ):
        """Build and execute the tool request."""
        tool_request = ToolRunRequest(
            tool=self._run.tool_name,
            target_url=target_url,
            namespace=self._run.namespace,
            oas_content=spec,
            dictionary_content=dictionary_content,
            interaction_budget=self._run.interaction_budget,
            timeout_seconds=self._settings.tool_timeout_seconds,
            enable_tracing=self._run.deployment_config.enable_tracing,
            enforce_timeout=self._settings.tool_timeout_enabled,
            execution_seed=self._run.tool_execution_seed,
            job_backoff_limit=self._settings.tool_job_max_restarts,
        )

        logger.info(
            "Running tool %s with interaction budget %d (timeout %ds)",
            tool_request.tool,
            tool_request.interaction_budget,
            tool_request.timeout_seconds,
        )

        await self._tool_manager.run_tool(
            tool_request,
            stop_event=self._stop_event,
            # Last chance to pull the tool pod's logs before its Job is deleted.
            final_log_pull=(
                self._collect_pod_logs_once if self._settings.pod_logs_enabled else None
            ),
        )

    async def _launch_periodic_telemetry_collection(self):
        """Periodically drain captured traffic while the run is active."""
        target_service = self._run.deployment_config.api.service_name
        actual_budget = self._run.interaction_budget * 1.05

        try:
            while self._run.status in {RunStatus.DEPLOYING, RunStatus.RUNNING_TOOL}:
                await self._collect_telemetry(target_service)
                count = await self._telemetry_repo.count_traffic_entries_for_run(self._run.id)
                if count >= actual_budget:
                    logger.debug(
                        "Interaction budget reached (%d/%d); stopping tool",
                        count,
                        actual_budget,
                    )
                    self._stop_event.set()
                    return
                await asyncio.sleep(self._settings.traffic_collection_interval_seconds)
        except asyncio.CancelledError:
            return

    async def _collect_telemetry(self, target_service: str):
        try:
            entries, candidate_cursor, warnings = await self._traffic_log_collector.collect(
                namespace=self._run.namespace,
                target_service=target_service,
                cursor=self._traffic_cursor,
            )
            for w in warnings:
                self._run.add_error(
                    f"Capture sidecar for {w.pod_name} in {w.namespace} restarted "
                    f"(epoch {w.old_epoch} -> {w.new_epoch}); buffered traffic may be lost"
                )
            if entries:
                await self._telemetry_repo.save_traffic_entries(self._run.id, entries)
            self._traffic_cursor = candidate_cursor
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("Periodic traffic collection failed: %s", e)

    async def _launch_periodic_pod_log_collection(self):
        """Periodically append pod logs to per-container files while the run is active."""
        try:
            while self._run.status in {RunStatus.DEPLOYING, RunStatus.RUNNING_TOOL}:
                await self._collect_pod_logs_once()
                await asyncio.sleep(self._settings.traffic_collection_interval_seconds)
        except asyncio.CancelledError:
            return

    async def _collect_pod_logs_once(self) -> None:
        try:
            await self._pod_log_collector.collect(
                namespace=self._run.namespace,
                output_dir=self._pod_log_dir,
                cursors=self._pod_log_cursors,
            )
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning("Pod log collection failed: %s", e)

    async def _launch_periodic_code_coverage_collection(self):
        """Periodically collect code coverage from all labeled pods."""
        active_tasks: dict[str, asyncio.Task] = {}
        try:
            targets = self._coverage_targets
            if not targets:
                logger.info("No coverage targets discovered, skipping collection")
                return

            while self._run.status in {RunStatus.DEPLOYING, RunStatus.RUNNING_TOOL}:
                cycle_ts = time.time()
                for target in targets:
                    service_name = target.service_name
                    # Prevent overlapping collections for the same service
                    if service_name not in active_tasks or active_tasks[service_name].done():
                        active_tasks[service_name] = asyncio.create_task(
                            self._collect_code_coverage(target, cycle_ts)
                        )

                await asyncio.sleep(self._code_coverage_sample_interval)

            # Wait for remaining tasks to complete after loop finishes
            if active_tasks:
                await asyncio.gather(*active_tasks.values(), return_exceptions=True)

        except asyncio.CancelledError:
            for task in active_tasks.values():
                if not task.done():
                    task.cancel()
            raise
        except Exception as e:
            logger.error("Fatal error in periodic coverage collection: %s", e)
            return

    async def _collect_code_coverage(self, target: CoverageTarget, cycle_ts: float):
        """Collect a single code coverage sample for one service and save it."""
        try:
            sample = await self._code_coverage_collector.collect(
                namespace=self._run.namespace,
                service_name=target.service_name,
                provider_type=target.provider,
                timestamp=cycle_ts,
            )
            if sample:
                await self._telemetry_repo.save_coverage_samples(self._run.id, [sample])
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(
                "Code coverage collection error for %s: %s",
                target.service_name,
                e,
            )

    async def _launch_periodic_trace_collection(
        self, run_start_time: float, last_collection_time: list[float]
    ):
        """Periodically collect distributed traces while the run is active."""
        last_collection_time[0] = run_start_time
        try:
            while self._run.status in {RunStatus.DEPLOYING, RunStatus.RUNNING_TOOL}:
                await self._collect_traces_once(last_collection_time[0])
                last_collection_time[0] = time.time() - 5
                await asyncio.sleep(
                    self._settings.traffic_collection_interval_seconds + random.uniform(-2, 2)
                )
        except asyncio.CancelledError:
            await self._collect_traces_once(last_collection_time[0])
            return

    async def _collect_traces_once(self, last_collection_time: float) -> None:
        """Collect traces for a single interval and save them."""
        start_time_us = int(last_collection_time * 1_000_000)
        end_time_us = int(time.time() * 1_000_000)
        target_services = [self._run.deployment_config.api.service_name]

        for target_service in target_services:
            try:
                spans = await self._trace_collector.collect(
                    namespace=self._run.namespace,
                    target_service=target_service,
                    start_time_us=start_time_us,
                    end_time_us=end_time_us,
                )
                if spans:
                    await self._telemetry_repo.save_trace_spans(self._run.id, spans)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                logger.warning(
                    "Trace collection failed for service %s: %s",
                    target_service,
                    e,
                )
