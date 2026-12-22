import asyncio
import logging

from kubernetes_asyncio import client as k8s_client

from restberus.server.config import Settings
from restberus.server.deployment.k8s import (
    PodStatusSummary,
    ServiceEndpointInfo,
)
from restberus.server.errors import DeploymentError, DeploymentTimeoutError

__all__ = ["K8sWaiter"]

logger = logging.getLogger(__name__)

_CAPTURE_SIDECAR_NAME = "traffic-proxy"


class K8sWaiter:
    """Poll Kubernetes for pod readiness and discover service endpoints."""

    def __init__(self, settings: Settings, core_api: k8s_client.CoreV1Api) -> None:
        """Initialize the Kubernetes waiter.

        Args:
            settings: The application settings containing kubeconfig info.
            core_api: Shared Kubernetes CoreV1Api instance.
        """
        self.settings = settings
        self._core = core_api

    async def wait_until_ready(
        self,
        namespace: str,
        *,
        timeout_seconds: int | None = None,
        poll_seconds: int | None = None,
    ) -> list[PodStatusSummary]:
        """Block until all pods in namespace are Ready or timeout.

        Args:
            namespace: The namespace to wait for pods to be ready in.
            timeout_seconds: The timeout period in seconds.
            poll_seconds: The poll period in seconds.

        Returns:
            list[PodStatusSummary]: A list of pod status summaries.

        Raises:
            DeploymentTimeoutError: If the pods are not ready within the timeout period.
            DeploymentError: If the namespace does not exist.
        """
        logger.debug("Waiting for pods in namespace %s to be ready.", namespace)
        timeout = timeout_seconds or self.settings.deployment_timeout_seconds
        poll = poll_seconds or self.settings.readiness_poll_seconds
        elapsed = 0

        while elapsed < timeout:
            summaries = await self._get_pod_summaries(namespace)
            not_ready = [
                {
                    "name": s.name,
                    "phase": s.phase,
                    "conditions": s.conditions,
                    "containers": s.container_ready,
                    "sidecars": s.sidecar_ready,
                }
                for s in summaries
                if not s.ready
            ]

            if summaries and all(s.ready for s in summaries):
                logger.debug("All %d pods ready in %s (%.0fs)", len(summaries), namespace, elapsed)
                return summaries

            logger.debug(
                "Waiting for pods in %s (%.0fs/%ds): not ready=%s",
                namespace,
                elapsed,
                timeout,
                [p["name"] for p in not_ready],
            )
            await asyncio.sleep(poll)
            elapsed += poll

        # Timeout path - include pod status for diagnostics
        summaries = await self._get_pod_summaries(namespace)
        failing = [s for s in summaries if not s.ready]
        failing_info = [
            {
                "name": p.name,
                "phase": p.phase,
                "conditions": p.conditions,
                "containers": p.container_ready,
                "sidecars": p.sidecar_ready,
            }
            for p in failing
        ]
        raise DeploymentTimeoutError(
            f"Timed out after {timeout}s waiting for pods in {namespace}",
            details={
                "failing_pods": failing_info,
            },
        )

    async def create_namespace(
        self,
        namespace: str,
        labels: dict[str, str],
    ) -> None:
        """Ensure a namespace exists and apply the specified labels.

        Args:
            namespace: The name of the namespace.
            labels: Dictionary of labels to apply.

        Raises:
            DeploymentError: If the namespace cannot be created or already exists.
        """
        body = k8s_client.V1Namespace(
            metadata=k8s_client.V1ObjectMeta(name=namespace, labels=labels)
        )

        logger.debug("Creating namespace %s", namespace)
        try:
            await self._core.create_namespace(body=body)
        except k8s_client.ApiException as exc:
            if exc.status == 409:  # Conflict - already exists
                logger.warning("Namespace %s already exists", namespace)
                raise DeploymentError(
                    f"Namespace {namespace} already exists", details={"error": str(exc)}
                )
            raise DeploymentError(
                f"Failed to create namespace {namespace}", details={"error": str(exc)}
            )

    async def discover_service_endpoints(self, namespace: str) -> list[ServiceEndpointInfo]:
        """List all ClusterIP services in namespace and return their endpoints.

        Args:
            namespace: The namespace to discover services in.

        Returns:
            list[ServiceEndpointInfo]: A list of service endpoint information.
        """
        services = await self._core.list_namespaced_service(namespace=namespace)
        endpoints: list[ServiceEndpointInfo] = []
        for svc in services.items:
            if svc.spec.type != "ClusterIP":
                continue
            for port in svc.spec.ports or []:
                endpoints.append(
                    ServiceEndpointInfo(
                        service_name=svc.metadata.name,
                        cluster_ip=svc.spec.cluster_ip or "",
                        port=port.port,
                        url=(
                            f"http://{svc.metadata.name}.{namespace}.svc.cluster.local:{port.port}"
                        ),
                    )
                )
        logger.debug("Discovered %d endpoints in %s", len(endpoints), namespace)
        return endpoints

    async def delete_namespace(
        self,
        namespace: str,
    ) -> None:
        """Delete a namespace.

        Args:
            namespace: The namespace to delete.

        Raises:
            DeploymentError: If the namespace cannot be deleted.
        """
        try:
            await self._core.delete_namespace(
                name=namespace,
                body=k8s_client.V1DeleteOptions(propagation_policy="Foreground"),
            )
        except k8s_client.ApiException as exc:
            if exc.status == 404:
                logger.debug("Namespace %s already gone", namespace)
            else:
                raise DeploymentError(
                    f"Failed to delete namespace {namespace}", details={"error": str(exc)}
                )

        logger.debug("Deleted namespace %s", namespace)

    async def delete_namespaces_by_label(self, label_selector: str) -> list[str]:
        """Best-effort delete of all namespaces matching a label selector.

        Used at startup to sweep run namespaces orphaned by a previous crash. Logs and
        continues on any error. Returns the names a delete was issued for.
        """
        try:
            namespaces = await self._core.list_namespace(label_selector=label_selector)
        except Exception as exc:
            logger.warning("Failed to list namespaces for sweep (%s): %s", label_selector, exc)
            return []

        deleted: list[str] = []
        for ns in namespaces.items:
            name = ns.metadata.name
            try:
                await self.delete_namespace(name)
                deleted.append(name)
            except Exception as exc:
                logger.warning("Failed to delete orphaned namespace %s: %s", name, exc)
        return deleted

    @staticmethod
    def _extract_conditions(conditions: list | None) -> tuple[list[str], bool]:
        """Summarize pod conditions as "type=status" strings and whether the pod is Ready."""
        result: list[str] = []
        ready = False
        if conditions:
            for c in conditions:
                result.append(f"{c.type}={c.status}")
                if c.type == "Ready" and c.status == "True":
                    ready = True
        return result, ready

    @staticmethod
    def _identify_sidecar_names(init_containers: list | None) -> set[str]:
        """Collect sidecar container names: the known istio-proxy plus native sidecars."""
        sidecar_names = {"istio-proxy"}
        if init_containers:
            for ic in init_containers:
                if ic.restart_policy == "Always":
                    sidecar_names.add(ic.name)
        return sidecar_names

    @staticmethod
    def _classify_container_statuses(
        container_statuses: list | None, sidecar_names: set[str]
    ) -> tuple[dict[str, bool], dict[str, bool]]:
        """Split regular-container readiness from sidecar readiness by container name."""
        container_ready: dict[str, bool] = {}
        sidecar_ready: dict[str, bool] = {}
        if container_statuses:
            for cs in container_statuses:
                if cs.name in sidecar_names:
                    sidecar_ready[cs.name] = cs.ready
                else:
                    container_ready[cs.name] = cs.ready
        return container_ready, sidecar_ready

    @staticmethod
    def _classify_init_container_statuses(
        init_container_statuses: list | None, sidecar_names: set[str]
    ) -> dict[str, bool]:
        """Readiness of native-sidecar init containers, keyed by name."""
        sidecar_ready: dict[str, bool] = {}
        if init_container_statuses:
            for ics in init_container_statuses:
                if ics.name in sidecar_names:
                    sidecar_ready[ics.name] = ics.ready
        return sidecar_ready

    async def _get_pod_summaries(self, namespace: str) -> list[PodStatusSummary]:
        pods = await self._core.list_namespaced_pod(namespace=namespace)
        result: list[PodStatusSummary] = []

        for pod in pods.items:
            conditions, ready = self._extract_conditions(pod.status.conditions)
            sidecar_names = self._identify_sidecar_names(pod.spec.init_containers)
            container_ready, sidecar_ready = self._classify_container_statuses(
                pod.status.container_statuses, sidecar_names
            )
            # Init-container statuses capture native sidecars not present above.
            sidecar_ready.update(
                self._classify_init_container_statuses(
                    pod.status.init_container_statuses, sidecar_names
                )
            )

            result.append(
                PodStatusSummary(
                    name=pod.metadata.name,
                    phase=pod.status.phase or "Unknown",
                    ready=ready,
                    conditions=conditions,
                    container_ready=container_ready,
                    sidecar_ready=sidecar_ready,
                )
            )
        return result

    async def get_restarted_app_containers(
        self, namespace: str, label_selector: str
    ) -> list[tuple[str, str, int]]:
        """Return ``(pod_name, container_name, restart_count)`` for app containers that restarted.

        Sidecars (``istio-proxy``, the capture ``traffic-proxy``, and any native
        sidecars) are skipped, so only application-container restarts are reported.
        A restart resets the container's in-memory state; callers use this to detect
        a System-Under-Test crash during a run.
        """
        pods = await self._core.list_namespaced_pod(
            namespace=namespace, label_selector=label_selector
        )
        restarted: list[tuple[str, str, int]] = []
        for pod in pods.items:
            status = pod.status
            if status is None:
                continue
            sidecar_names = self._identify_sidecar_names(pod.spec.init_containers)
            sidecar_names.add(_CAPTURE_SIDECAR_NAME)
            for cs in status.container_statuses or []:
                if cs.name in sidecar_names:
                    continue
                count = cs.restart_count or 0
                if count > 0:
                    restarted.append((pod.metadata.name, cs.name, count))
        return restarted

    async def wait_for_http_readiness(
        self,
        namespace: str,
        service_name: str,
        port: int,
        path: str = "/",
        timeout_seconds: int | None = None,
        poll_seconds: int | None = None,
    ) -> None:
        """Poll the Kubernetes service proxy until the application responds.

        Uses the API proxy endpoint `/api/v1/namespaces/{namespace}/services/{service_name}:{port}/proxy{path}`
        to probe whether HTTP routing to the application is available. If the probe
        returns a definitive HTTP response (non-proxy-errors) the service is
        considered ready. On repeated proxy errors (e.g., 502/503/504) this will
        retry until `timeout_seconds` is exceeded.

        Raises:
            DeploymentTimeoutError: If the probe does not succeed within the timeout.
        """
        timeout = timeout_seconds or self.settings.deployment_timeout_seconds
        poll = poll_seconds or self.settings.readiness_poll_seconds
        elapsed = 0

        # Build the service proxy path
        proxy_path = f"/api/v1/namespaces/{namespace}/services/{service_name}:{port}/proxy{path}"

        logger.debug(
            "Probing HTTP readiness for service %s:%s via proxy %s",
            service_name,
            port,
            proxy_path,
        )

        while elapsed < timeout:
            try:
                await self._core.api_client.call_api(  # type: ignore
                    proxy_path,
                    "GET",
                    response_types_map={200: "str"},
                )
                logger.debug("HTTP readiness probe succeeded for %s:%s", service_name, port)
                return
            except k8s_client.ApiException as exc:
                status = getattr(exc, "status", None)
                # Any 5xx (gateway/proxy error or an app error during startup) means the
                # service is not ready yet; keep retrying until timeout.
                if status is not None and status >= 500:
                    logger.debug(
                        "Service proxy returned %s for %s:%s, retrying...",
                        status,
                        service_name,
                        port,
                    )
                else:
                    logger.debug(
                        "Service proxy returned ApiException status=%s; treating as ready",
                        status,
                    )
                    return
            except Exception as exc:  # pragma: no cover - defensive
                logger.debug("HTTP readiness probe error for %s:%s: %s", service_name, port, exc)

            await asyncio.sleep(poll)
            elapsed += poll

        raise DeploymentTimeoutError(
            f"Timed out after {timeout}s waiting for HTTP readiness of {service_name}:{port}",
            details={"service": service_name, "namespace": namespace},
        )

    async def disable_namespace_mtls(self, namespace: str) -> None:
        """Create or patch a PeerAuthentication to disable mTLS for the given namespace, if the CR already exists, it will be patched.

        Args:
            namespace: The namespace to disable mTLS for.

        """
        api = k8s_client.CustomObjectsApi(self._core.api_client)  # type: ignore
        group = "security.istio.io"
        version = "v1beta1"
        plural = "peerauthentications"
        name = "restberus-disable-mtls"

        body = {
            "apiVersion": f"{group}/{version}",
            "kind": "PeerAuthentication",
            "metadata": {"name": name, "namespace": namespace},
            "spec": {"mtls": {"mode": "DISABLE"}},
        }

        should_patch = False
        try:
            await api.create_namespaced_custom_object(
                group,
                version,
                namespace,
                plural,
                body,
            )
            logger.debug("Created PeerAuthentication %s in namespace %s", name, namespace)
        except k8s_client.ApiException as exc:
            if exc.status == 409:
                should_patch = True
            else:
                logger.warning("Failed to create PeerAuthentication in %s: %s", namespace, exc)
        except Exception as e:
            logger.warning("Unexpected error creating PeerAuthentication in %s: %s", namespace, e)

        if not should_patch:
            return

        try:
            await api.patch_namespaced_custom_object(
                group,
                version,
                namespace,
                plural,
                name,
                {"spec": body["spec"]},
            )
            logger.debug("Patched PeerAuthentication %s in namespace %s", name, namespace)
        except Exception as e:
            logger.warning("Failed to patch PeerAuthentication %s in %s: %s", name, namespace, e)
