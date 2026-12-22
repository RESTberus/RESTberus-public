"""Incrementally append pod logs to per-container gzip files on disk."""

import asyncio
import gzip
import logging
import math
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from kubernetes_asyncio import client as k8s_client

from restberus.server.config import Settings

logger = logging.getLogger(__name__)

__all__ = ["PodLogCollector", "PodLogCursor", "sanitize_log_name"]

TOOL_POD_LABEL = "restberus/tool"

# Kubelet prefixes each line with an RFC3339Nano timestamp when timestamps=True.
# The offset is "Z" on UTC hosts but a numeric offset such as "+02:00" on non-UTC
# hosts, so accept every RFC3339 offset form rather than just UTC.
_TS_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})"
    r"(?:\.(\d{1,9}))?(Z|[+-]\d{2}:?\d{2})"
    r" "
)

# Extra window on since_seconds pulls so clock skew between the orchestrator and the
# kubelet cannot drop lines; the timestamp dedupe discards the overlap.
_SINCE_OVERLAP_SECONDS = 5


def sanitize_log_name(name: str) -> str:
    """Make a pod/service/run identifier safe for use as a file or directory name."""
    return re.sub(r"[^A-Za-z0-9._-]", "-", name)


@dataclass
class PodLogCursor:
    """Per-container collection state, keyed by output file stem; owned by RunManager."""

    last_ts: str = ""  # padded RFC3339 key of the last written line; "" = from the start
    restart_count: int = 0
    pod_uid: str = ""
    bytes_written: int = 0
    capped: bool = False


class PodLogCollector:
    """Pulls pod logs incrementally and appends them to gzip files.

    Covers the app container of every SUT pod (the container named after the pod's
    ``app`` label) and the ``tool`` container of tool Job pods. Sidecars and mongo
    pods have no container matching their ``app`` label, so they fall out naturally.
    """

    def __init__(self, settings: Settings, core_api: k8s_client.CoreV1Api) -> None:
        """Initialize the pod log collector.

        Args:
            settings: Application settings for size cap and defaults.
            core_api: Shared Kubernetes CoreV1Api instance.
        """
        self._settings = settings
        self._core = core_api

    async def collect(
        self, namespace: str, output_dir: Path, cursors: dict[str, PodLogCursor]
    ) -> None:
        """Append all new log lines from eligible containers in ``namespace``.

        Args:
            namespace: The Kubernetes namespace to scan.
            output_dir: Directory receiving ``<stem>.log.gz`` files.
            cursors: Mutable per-stem collection state, advanced in place.
        """
        try:
            pods = await self._core.list_namespaced_pod(namespace=namespace)
        except Exception as exc:
            logger.error("Failed to list pods for log collection in %s: %s", namespace, exc)
            return

        for pod in pods.items:
            target = self._eligible_target(pod)
            if target is None:
                continue
            container, stem = target
            cursor = cursors.setdefault(stem, PodLogCursor())
            try:
                await self._collect_container(
                    namespace, pod, container, cursor, output_dir / f"{stem}.log.gz"
                )
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "Failed to collect logs from pod %s in %s: %s",
                    pod.metadata.name,
                    namespace,
                    exc,
                )

    @staticmethod
    def _eligible_target(pod) -> tuple[str, str] | None:
        """Return ``(container_name, file_stem)`` for pods whose logs we keep."""
        labels = pod.metadata.labels or {}
        if TOOL_POD_LABEL in labels:
            return "tool", sanitize_log_name(f"tool-{pod.metadata.name}")
        app = labels.get("app")
        if app and any(c.name == app for c in (pod.spec.containers or [])):
            return app, sanitize_log_name(app)
        return None

    async def _collect_container(
        self,
        namespace: str,
        pod,
        container: str,
        cursor: PodLogCursor,
        path: Path,
    ) -> None:
        """Pull new lines for one container, handling restarts and pod recreation."""
        if cursor.capped:
            return
        status = next(
            (cs for cs in (pod.status.container_statuses or []) if cs.name == container), None
        )
        if status is None:
            return

        uid = pod.metadata.uid or ""
        if cursor.pod_uid and uid != cursor.pod_uid:
            cursor.restart_count = 0  # recreated pod; timestamp dedupe guards duplicates
        cursor.pod_uid = uid

        restarts = status.restart_count or 0
        waiting = status.state is None or status.state.waiting is not None
        if waiting and restarts == cursor.restart_count and cursor.restart_count == 0:
            return  # never started (e.g. tool pod still Pending)

        if restarts > cursor.restart_count:
            # Capture the dead instance's tail; dedupe drops lines already on disk.
            prev = await self._read_log(namespace, pod.metadata.name, container, previous=True)
            await self._append_new_lines(prev, cursor, path)
            cursor.restart_count = restarts

        if waiting:
            return  # no live instance to read (e.g. CrashLoopBackOff)

        text = await self._read_log(
            namespace,
            pod.metadata.name,
            container,
            since_seconds=self._since_seconds(cursor.last_ts),
        )
        await self._append_new_lines(text, cursor, path)

    async def _read_log(
        self,
        namespace: str,
        pod_name: str,
        container: str,
        *,
        since_seconds: int | None = None,
        previous: bool = False,
    ) -> str:
        kwargs: dict = {}
        if since_seconds is not None:
            kwargs["since_seconds"] = since_seconds
        if previous:
            kwargs["previous"] = True
        return await self._core.read_namespaced_pod_log(
            name=pod_name,
            namespace=namespace,
            container=container,
            timestamps=True,
            **kwargs,
        )

    @staticmethod
    def _ts_key(line: str) -> str | None:
        """Fixed-width UTC timestamp key so lexicographic order equals chronological order."""
        m = _TS_RE.match(line)
        if m is None:
            return None
        frac = (m.group(3) or "")[:6].ljust(6, "0")
        try:
            parsed = datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}.{frac}{m.group(4)}")
        except ValueError:
            return None
        return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    @staticmethod
    def _since_seconds(last_ts: str) -> int | None:
        """Window covering everything after the cursor; ``None`` requests full history."""
        if not last_ts:
            return None
        try:
            last = datetime.fromisoformat(last_ts).timestamp()
        except ValueError:
            return None
        return max(1, math.ceil(time.time() - last)) + _SINCE_OVERLAP_SECONDS

    @classmethod
    def _filter_new_lines(cls, text: str, last_ts: str) -> tuple[list[str], str]:
        """Return the lines newer than ``last_ts`` and the highest timestamp key seen."""
        kept: list[str] = []
        keeping = False  # untimestamped continuation lines inherit the previous decision
        max_key = last_ts
        for line in text.splitlines(keepends=True):
            key = cls._ts_key(line)
            if key is None:
                if keeping:
                    kept.append(line)
                continue
            keeping = key > last_ts
            if keeping:
                kept.append(line)
                if key > max_key:
                    max_key = key
        return kept, max_key

    async def _append_new_lines(self, text: str, cursor: PodLogCursor, path: Path) -> None:
        """Filter lines past the cursor, advance it, and append them to the gzip file."""
        if not text:
            return
        kept, max_key = self._filter_new_lines(text, cursor.last_ts)
        if not kept:
            return

        data = "".join(kept)
        if not data.endswith("\n"):
            data += "\n"
        encoded = data.encode("utf-8", errors="replace")

        remaining = self._settings.pod_log_max_bytes_per_container - cursor.bytes_written
        if len(encoded) >= remaining:
            encoded = encoded[:remaining]
            cursor.capped = True
            logger.warning(
                "Pod log %s reached the %d-byte cap; further lines are dropped",
                path.name,
                self._settings.pod_log_max_bytes_per_container,
            )

        cursor.bytes_written += len(encoded)
        cursor.last_ts = max_key
        if encoded:
            await self._append_gzip(path, encoded)

    @staticmethod
    async def _append_gzip(path: Path, data: bytes) -> None:
        """Append one gzip member; readers see the members as a single stream."""

        def _write() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("ab") as f, gzip.GzipFile(fileobj=f, mode="wb") as gz:
                gz.write(data)

        await asyncio.to_thread(_write)
