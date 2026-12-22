import base64
import logging

from kubernetes_asyncio import client as k8s_client

from restberus.server.config import Settings
from restberus.server.telemetry.k8s_api import parse_k8s_api_response
from restberus.server.telemetry.telemetry import (
    PullResponse,
    SidecarRestartWarning,
    TrafficCursor,
    TrafficEntry,
)

logger = logging.getLogger(__name__)


class TrafficLogCollector:
    """Pulls captured traffic from in-pod mitmproxy capture sidecars."""

    def __init__(self, settings: Settings, core_api: k8s_client.CoreV1Api) -> None:
        """Initialize the traffic log collector.

        Args:
            settings: Application settings for kubeconfig and defaults.
            core_api: Shared Kubernetes CoreV1Api instance.
        """
        self.settings = settings
        self._core = core_api

    async def collect(
        self,
        namespace: str,
        target_service: str,
        cursor: TrafficCursor | None,
    ) -> tuple[list[TrafficEntry], TrafficCursor | None, list[SidecarRestartWarning]]:
        """Pull buffered traffic from the target pod's capture endpoint.

        Args:
            namespace: The Kubernetes namespace to scan.
            target_service: Target service name to filter pods by.
            cursor: Committed cursor from the previous cycle (read-only).

        Returns:
            A tuple of (traffic entries, new cursor, warnings about sidecar restarts).
        """
        entries: list[TrafficEntry] = []
        warnings: list[SidecarRestartWarning] = []
        candidate_cursor: TrafficCursor | None = cursor

        for pod_name in await self._list_target_pods(namespace, target_service):
            try:
                response, new_cursor, epoch_changed = await self._fetch_from_pod_with_warnings(
                    namespace, pod_name, cursor
                )
            except RuntimeError:
                return entries, candidate_cursor, warnings
            except Exception as exc:
                logger.warning(
                    "Failed to collect traffic from pod %s in %s: %s",
                    pod_name,
                    namespace,
                    exc,
                )
                continue

            if epoch_changed and cursor:
                warnings.append(
                    SidecarRestartWarning(
                        pod_name=pod_name,
                        namespace=namespace,
                        old_epoch=cursor.epoch,
                        new_epoch=new_cursor.epoch if new_cursor else "",
                    )
                )

            if response is None or not response.epoch:
                continue

            after = new_cursor.seq if new_cursor else 0
            max_seq = after
            for rec in response.records:
                seq = int(rec.get("seq", 0) or 0)
                if seq > max_seq:
                    max_seq = seq
                entry = self._record_to_entry(rec, target_service)
                if entry is not None:
                    entries.append(entry)
            candidate_cursor = TrafficCursor(epoch=response.epoch, seq=max_seq)

        if entries:
            logger.debug(
                "Collected %d traffic entries for service %s in namespace %s",
                len(entries),
                target_service,
                namespace,
            )
        return entries, candidate_cursor, warnings

    async def _fetch_from_pod_with_warnings(
        self, namespace: str, pod_name: str, prev_cursor: TrafficCursor | None
    ) -> tuple[PullResponse | None, TrafficCursor | None, bool]:
        """Fetch records from one pod, handling sidecar epoch changes.

        If the sidecar restarted (epoch changed), re-fetches from seq 0 under the
        new epoch so no records from the new instance are missed.

        Returns:
            ``(response, new_cursor, epoch_changed)`` - the parsed response,
            the cursor for the new epoch, and whether an epoch change was detected.
        """
        after = prev_cursor.seq if prev_cursor else 0
        response = await self._fetch_from_pod(namespace, pod_name, after)
        epoch_changed = False

        if response and prev_cursor and response.epoch and response.epoch != prev_cursor.epoch:
            logger.warning(
                "Capture sidecar for pod %s in %s restarted "
                "(epoch %s -> %s); resetting cursor, "
                "traffic buffered before restart may be lost",
                pod_name,
                namespace,
                prev_cursor.epoch,
                response.epoch,
            )
            response = await self._fetch_from_pod(namespace, pod_name, 0)
            epoch_changed = True

        if response and response.epoch:
            seq = 0 if epoch_changed else (prev_cursor.seq if prev_cursor else 0)
            return response, TrafficCursor(epoch=response.epoch, seq=seq), epoch_changed
        return None, None, epoch_changed

    async def _fetch_from_pod(
        self, namespace: str, pod_name: str, after: int
    ) -> PullResponse | None:
        """Fetch ``{epoch, records}`` with ``seq > after`` from one pod's endpoint."""
        port = self.settings.capture_drain_port
        path = f"/api/v1/namespaces/{namespace}/pods/{pod_name}:{port}/proxy/drain"
        response = await self._core.api_client.call_api(  # type: ignore
            path,
            "GET",
            query_params=[("after", str(after))],
            auth_settings=["BearerToken"],
            response_types_map={200: "object"},
            _return_http_data_only=True,
        )
        data = parse_k8s_api_response(response)
        if data is None:
            return None
        records = data.get("records", [])
        return PullResponse(
            epoch=str(data.get("epoch", "")),
            records=records if isinstance(records, list) else [],
        )

    async def _list_target_pods(self, namespace: str, target_service: str) -> list[str]:
        """Return the names of pods backing ``target_service``."""
        try:
            pods = await self._core.list_namespaced_pod(
                namespace=namespace, label_selector=f"app={target_service}"
            )
            if not pods.items:
                pods = await self._core.list_namespaced_pod(
                    namespace=namespace,
                    label_selector=f"app.kubernetes.io/name={target_service}",
                )
        except Exception as exc:
            logger.error("Failed to list pods for collection in %s: %s", namespace, exc)
            return []
        return [pod.metadata.name for pod in pods.items]

    @staticmethod
    def _decode_response_body(rec: dict) -> str:
        """Decode the base64-encoded response body from a capture record."""
        raw_body = rec.get("res_body", "")
        try:
            return base64.b64decode(raw_body).decode("utf-8", errors="replace")
        except Exception:
            return raw_body if isinstance(raw_body, str) else ""

    @staticmethod
    def _record_to_entry(rec: dict, service_name: str) -> TrafficEntry | None:
        try:
            res_body = TrafficLogCollector._decode_response_body(rec)

            status = int(rec.get("status") or 0)
            if status == 503 and res_body.startswith("upstream connect error"):
                return None

            request_id = rec["request_id"]
            return TrafficEntry(
                method=rec["method"],
                path=rec["path"],
                status=status,
                res_body=res_body,
                timestamp=float(rec["ts"]),
                service_name=service_name,
                request_id=request_id,
            )
        except KeyError, ValueError, TypeError:
            logger.warning("Dropping malformed traffic record: %s", rec)
            return None
