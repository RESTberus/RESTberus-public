"""Collector for distributed traces from Jaeger."""

import asyncio
import logging
import re
from typing import Any
from urllib.parse import urlparse

from kubernetes_asyncio import client as k8s_client

from restberus.server.config import Settings
from restberus.server.telemetry.k8s_api import parse_k8s_api_response
from restberus.server.telemetry.telemetry import SpanKind, TraceSpan

logger = logging.getLogger(__name__)


class TraceCollector:
    """Queries Jaeger's HTTP API to retrieve distributed traces."""

    def __init__(self, settings: Settings, core_api: k8s_client.CoreV1Api) -> None:
        """Initialize the trace collector.

        Args:
            settings: Application settings for kubeconfig and defaults.
            core_api: Shared Kubernetes CoreV1Api instance.
        """
        self.settings = settings
        self._core = core_api

        self._jaeger_service_name = settings.jaeger_service_name
        self._jaeger_service_port = settings.jaeger_service_port
        self._query_max_retries = settings.jaeger_query_max_retries
        self._query_retry_base_delay = settings.jaeger_query_retry_base_delay

    async def collect(
        self,
        namespace: str,
        target_service: str,
        start_time_us: int,
        end_time_us: int,
    ) -> list[TraceSpan]:
        """Query Jaeger for all traces involving target_service in the time window.

        Args:
            namespace: The experiment namespace (used for service discovery context).
            target_service: The service name to filter traces by.
            start_time_us: Start time in microseconds epoch.
            end_time_us: End time in microseconds epoch.

        Returns:
            A list of TraceSpan objects collected from Jaeger.
        """
        try:
            traces = await self._query_jaeger(
                service=f"{target_service}.{namespace}",
                start_us=start_time_us,
                end_us=end_time_us,
            )
        except RuntimeError:
            return []  # session is closed so we are shutting down
        except Exception as exc:
            logger.warning(
                "Failed to query Jaeger for service %s in namespace %s: %s",
                target_service,
                namespace,
                exc,
            )
            return []

        spans = self._parse_traces(traces)
        logger.debug(
            "Collected %d trace spans for service %s in namespace %s",
            len(spans),
            target_service,
            namespace,
        )
        return spans

    async def _query_jaeger(
        self,
        service: str,
        start_us: int,
        end_us: int,
        limit: int = 5000,
    ) -> list[dict[str, Any]]:
        """Query Jaeger's HTTP API for traces.

        Args:
            service: Service name to filter by.
            start_us: Start time in microseconds.
            end_us: End time in microseconds.
            limit: Maximum number of traces to return.

        Returns:
            Raw JSON traces from Jaeger API.
        """
        path = (
            f"/api/v1/namespaces/{self.settings.istio_namespace}/services/"
            f"{self._jaeger_service_name}:{self._jaeger_service_port}/proxy/jaeger/api/traces"
        )

        params = {
            "service": service,
            "start": start_us,
            "end": end_us,
            "limit": limit,
        }

        response = await self._call_api_with_retry(path, params)

        payload = parse_k8s_api_response(response)
        if payload is None:
            raise RuntimeError(f"Unexpected Jaeger API response: {type(response).__name__}")

        if "data" not in payload:
            logger.warning("Jaeger API response missing 'data' field: %s", payload)
            return []

        return payload["data"]

    async def _call_api_with_retry(self, path: str, params: dict[str, Any]) -> Any:
        """Call the kube-apiserver Jaeger proxy, retrying transient failures with backoff.

        Args:
            path: The apiserver proxy path to query.
            params: Query parameters for the Jaeger traces endpoint.

        Returns:
            The raw response body from the apiserver proxy.
        """
        query_params = [(k, str(v)) for k, v in params.items()]
        retry_delay = self._query_retry_base_delay

        for attempt in range(self._query_max_retries):
            try:
                return await self._core.api_client.call_api(  # type: ignore
                    path,
                    "GET",
                    query_params=query_params,
                    auth_settings=["BearerToken"],
                    response_types_map={200: "object"},
                    _return_http_data_only=True,
                )
            except RuntimeError:
                raise
            except k8s_client.ApiException as exc:
                # Only server-side (>=500) proxy errors are transient; 4xx won't change on retry.
                status = getattr(exc, "status", None)
                if status is not None and status < 500:
                    raise
                last_exc: Exception = exc
            except Exception as exc:
                # Network/EOF errors surface as aiohttp client errors, not ApiException.
                last_exc = exc

            if attempt < self._query_max_retries - 1:
                logger.warning(
                    "Attempt %d/%d to query Jaeger failed: %s. Retrying in %.1fs...",
                    attempt + 1,
                    self._query_max_retries,
                    last_exc,
                    retry_delay,
                )
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 16.0)
            else:
                logger.error(
                    "All %d attempts to query Jaeger failed: %s",
                    self._query_max_retries,
                    last_exc,
                )
                raise last_exc

        raise RuntimeError("unreachable: Jaeger query retry loop exhausted without returning")

    def _parse_traces(self, traces: list[dict[str, Any]]) -> list[TraceSpan]:
        """Parse Jaeger trace JSON into TraceSpan objects.

        Args:
            traces: Raw trace data from Jaeger API.

        Returns:
            List of TraceSpan objects.
        """
        spans: list[TraceSpan] = []

        for trace in traces:
            processes = trace.get("processes", {})
            for span_data in trace.get("spans", []):
                try:
                    span = self._parse_span(span_data, processes)
                except Exception as e:
                    logger.warning("Failed to parse span: %s", e)
                    continue
                spans.append(span)

        return spans

    @staticmethod
    def _parse_tags(tags: list[dict[str, Any]]) -> dict[str, Any]:
        """Convert Jaeger tag entries into a key/value dict, coercing by declared vType."""
        tags_dict: dict[str, Any] = {}
        for tag in tags:
            key = tag.get("key")
            if key is None:
                continue
            value = tag.get("value")
            vtype = tag.get("vType")
            if vtype is None:
                vtype = tag.get("type")

            if vtype == "string":
                tags_dict[key] = str(value) if value is not None else None
            elif vtype == "bool":
                tags_dict[key] = bool(value) if value is not None else None
            elif vtype == "int64":
                tags_dict[key] = int(value) if value is not None else None
            elif vtype == "double":
                tags_dict[key] = float(value) if value is not None else None
            else:
                tags_dict[key] = value
        return tags_dict

    @staticmethod
    def _parse_status_code(status_code: Any) -> int | None:
        """Coerce a raw http.status_code tag value to int, or None when absent/invalid."""
        if status_code is None:
            return None
        try:
            code = int(status_code)
        except ValueError, TypeError:
            return None

        return code if code != 0 else None

    @staticmethod
    def _parse_path_from_url(http_url: str | None) -> str | None:
        if not http_url:
            return None
        try:
            path = urlparse(http_url).path
            # remove /tcp:/ip:port from path if present (added by internal proxy/Sleuth routing)
            return re.sub(r"^/tcp:/[0-9\.]+:\d+", "", path)
        except Exception:
            return http_url

    @staticmethod
    def _parse_service_name(
        process_id: str | None, processes: dict[str, Any], tags_dict: dict[str, Any]
    ) -> str:
        """Resolve the span's service name."""
        if process_id and process_id in processes:
            service_name = processes[process_id].get("serviceName", "unknown")
            service_name = service_name.lower().split(".")[0]
            return service_name

        if "istio.canonical_service" in tags_dict:
            return str(tags_dict["istio.canonical_service"])

        raise ValueError("Unable to determine service name for span")

    @staticmethod
    def _parse_parent_span_id(span_data: dict[str, Any]) -> str | None:
        """Return the first CHILD_OF / FOLLOWS_FROM reference's spanID, if any."""
        for ref in span_data.get("references", []):
            if ref.get("refType") in ("CHILD_OF", "FOLLOWS_FROM"):
                return ref.get("spanID")
        return None

    @staticmethod
    def _parse_operation_name(operation_name: str, method: str | None, path: str | None) -> str:
        """Replace wildcard / cluster-local operation names with a method+path signature."""
        if operation_name.endswith("/*") or ".svc.cluster.local" in operation_name:
            if method and path:
                return f"{method} {path}"
            elif path:
                return path
            elif method:
                return method
        return operation_name

    def _parse_span(self, span_data: dict[str, Any], processes: dict[str, Any]) -> TraceSpan:
        """Parse a single Jaeger span into a TraceSpan.

        Args:
            trace_id: The trace ID this span belongs to.
            span_data: Raw span data from Jaeger.
            processes: The processes dictionary from the trace to resolve service names.

        Returns:
            A TraceSpan object.
        """
        tags_dict = self._parse_tags(span_data.get("tags", []))

        trace_id = span_data["traceID"]
        span_id = span_data["spanID"]

        request_id = tags_dict.get("guid:x-request-id", None)
        if request_id is None:
            raise ValueError("request_id is required for TraceSpan")

        parent_span_id = self._parse_parent_span_id(span_data)

        # Extract HTTP metadata from tags
        method = tags_dict.get("http.method")
        http_url = tags_dict.get("http.url")
        path = self._parse_path_from_url(http_url)
        status_code = self._parse_status_code(tags_dict.get("http.status_code"))

        # Extract other metadata
        service_name = self._parse_service_name(span_data.get("processID"), processes, tags_dict)
        start_time_us = int(span_data.get("startTime", 0))
        duration_us = int(span_data.get("duration", 0))
        peer_ip = tags_dict.get("peer.address")
        kind = tags_dict.get("span.kind")
        if kind is not None:
            kind = SpanKind(kind.lower())

        return TraceSpan(
            trace_id=trace_id,
            span_id=span_id,
            request_id=request_id,
            parent_span_id=parent_span_id,
            service_name=service_name,
            kind=kind,
            status_code=status_code,
            method=method,
            path=path,
            start_time_us=start_time_us,
            duration_us=duration_us,
            peer_ip=peer_ip,
        )
