"""JaCoCo coverage provider implementation using Kubernetes exec."""

import asyncio
import csv
import io
import logging
import time

from kubernetes_asyncio import client as k8s_client
from kubernetes_asyncio.stream import WsApiClient

from restberus.server.config import Settings
from restberus.server.deployment.deployment_config import CoverageProviderName
from restberus.server.telemetry.code_coverage.code_coverage_collector import (
    CodeCoverageProvider,
    CoverageCollectionError,
)
from restberus.server.telemetry.telemetry import CodeCoverageSample
from restberus.server.utils import generate_random_string

logger = logging.getLogger(__name__)

__all__ = ["JacocoProvider"]

# The container names its own layout: only the image knows which JaCoCo it was built against
# and where its class files landed. Images declaring neither fall back to these paths.
DEFAULT_CLI_JAR = "/infrastructure/jacoco/org.jacoco.cli-0.8.7-nodeps.jar"
DEFAULT_CLASSFILES_DIR = "/api/classes/"

CLI_REF = f'"${{JACOCO_CLI:-{DEFAULT_CLI_JAR}}}"'
CLASSFILES_REF = f'"${{JACOCO_CLASSFILES:-{DEFAULT_CLASSFILES_DIR}}}"'

# The exec API gives us no exit code, so the script says on stdout what it resolved and
# whether it worked: a setup line, then either the CSV or the sentinel plus JaCoCo's output.
SETUP_MARKER = "__JACOCO_SETUP__="
ERROR_SENTINEL = "__JACOCO_ERROR__"

# First column of JaCoCo's CSV report: where the report begins in the exec output.
CSV_HEADER_PREFIX = "GROUP,"

AGENT_PORT = 12345

PREFLIGHT_ATTEMPTS = 5
PREFLIGHT_RETRY_DELAY_SECONDS = 2


class JacocoProvider(CodeCoverageProvider):
    """Collects JaCoCo coverage from Java pods using Kubernetes exec."""

    def __init__(self, settings: Settings, core_api: k8s_client.CoreV1Api) -> None:
        self.settings = settings
        self._core = core_api
        self._exec_semaphore = asyncio.Semaphore(10)

    @property
    def name(self) -> CoverageProviderName:
        """Get the unique name of the coverage provider."""
        return CoverageProviderName.JACOCO

    async def collect(
        self, namespace: str, service_name: str, timestamp: float | None = None
    ) -> CodeCoverageSample | None:
        """Execute JaCoCo dump and report in the pod, then parse CSV."""
        try:
            _, sample = await self._dump_and_report(namespace, service_name, timestamp)
            return sample
        except CoverageCollectionError as e:
            logger.error("%s", e)
            return None
        except Exception as e:
            logger.error("Failed to collect coverage for %s in %s: %s", service_name, namespace, e)
            return None

    async def preflight(self, namespace: str, service_name: str) -> str:
        """Verify the service can produce a JaCoCo report, and report the setup it resolved.

        Raises CoverageCollectionError if no usable report can be produced, so that a
        misconfigured image (wrong JaCoCo version, missing jar, no class files) fails the
        run up front instead of silently yielding no coverage for its whole duration.
        """
        delay = PREFLIGHT_RETRY_DELAY_SECONDS
        last_error: Exception | None = None
        for attempt in range(PREFLIGHT_ATTEMPTS):
            try:
                # The JVM may still be warming up right after the deployment reports ready,
                # so a first dump can legitimately fail; only a persistent failure is fatal.
                setup, sample = await self._dump_and_report(namespace, service_name)
                if sample is not None:
                    logger.info("Coverage preflight passed for %s (%s)", service_name, setup)
                    return setup
                last_error = CoverageCollectionError(
                    f"JaCoCo produced no usable coverage rows for '{service_name}' ({setup})"
                )
            # Right after a deployment reports ready the pod may still be settling, so a
            # transient k8s error deserves the same retry as a JaCoCo one; only a persistent
            # failure is fatal. CancelledError is a BaseException and still propagates.
            except Exception as e:
                last_error = e

            if attempt < PREFLIGHT_ATTEMPTS - 1:
                await asyncio.sleep(delay)
                delay *= 2

        raise CoverageCollectionError(
            f"Coverage preflight failed for '{service_name}' after {PREFLIGHT_ATTEMPTS} "
            f"attempts: {last_error}"
        )

    async def _dump_and_report(
        self, namespace: str, service_name: str, timestamp: float | None = None
    ) -> tuple[str, CodeCoverageSample | None]:
        """Dump the agent's execution data, build a CSV report, and parse it.

        Returns the setup the container resolved (CLI jar and class files dir) alongside the
        sample, so that every report says which JaCoCo produced it, and from which classes,
        without costing a second exec.
        """
        pod_name = await self._get_pod_name(namespace, service_name)
        if not pod_name:
            raise CoverageCollectionError(
                f"No running pod found for service '{service_name}' in {namespace}"
            )

        containers = await self._get_containers_in_pod(namespace, pod_name)
        container_name = self._filter_out_istio_containers(containers)

        if timestamp is None:
            timestamp = time.time()

        output = await self._exec_in_pod(
            namespace,
            pod_name,
            self._build_report_command(service_name),
            container_name=container_name,
        )
        setup, body = self._split_setup_marker(output)

        if ERROR_SENTINEL in body:
            _, _, failure = body.partition(ERROR_SENTINEL)
            raise CoverageCollectionError(
                f"JaCoCo failed for '{service_name}' in {namespace} ({setup}): {failure.strip()}"
            )

        sample = self._parse_jacoco_csv(body, timestamp, service_name)
        if sample is None:
            # JaCoCo succeeded, so this is not a collection error; but a target that reported
            # rows at preflight and stops mid-run would otherwise just go quiet.
            logger.warning(
                "JaCoCo reported no coverage rows for '%s' in %s (%s)",
                service_name,
                namespace,
                setup,
            )
        return setup, sample

    @staticmethod
    def _split_setup_marker(output: str) -> tuple[str, str]:
        """Peel the setup the script reported (cli + classfiles) out of its output.

        The exec API merges stdout and stderr, so anything the container writes to stderr (a
        shell locale warning, say) can push the marker off the first line. Scan for it rather
        than assuming its position.
        """
        setup = "setup unknown"
        body: list[str] = []
        for line in output.splitlines(keepends=True):
            if line.startswith(SETUP_MARKER):
                setup = line[len(SETUP_MARKER) :].strip()
                continue
            body.append(line)
        return setup, "".join(body)

    @staticmethod
    def _build_report_command(service_name: str) -> list[str]:
        """Build the in-pod dump + report + print + clean-up command.

        A single sh -c keeps this to one Kubernetes exec (WSS connection); polling many
        services with several execs each has caused 500s from the API server. After the
        SETUP_MARKER line, stdout must carry nothing but the CSV, so JaCoCo's own output is
        buffered to a file and only printed, behind ERROR_SENTINEL, when something failed.
        """
        file_id = generate_random_string(8)
        exec_file = f"/tmp/jacoco_{service_name}_{file_id}.exec"
        csv_file = f"/tmp/jacoco_{service_name}_{file_id}.csv"
        err_file = f"/tmp/jacoco_{service_name}_{file_id}.err"

        script = (
            f"CLI={CLI_REF}; CLASSES={CLASSFILES_REF}; "
            f'echo "{SETUP_MARKER}cli=$CLI classfiles=$CLASSES"; '
            f'java -jar "$CLI" dump --address localhost --port {AGENT_PORT} '
            f"--destfile {exec_file} > {err_file} 2>&1 && "
            f'java -jar "$CLI" report {exec_file} --csv {csv_file} '
            f'--classfiles "$CLASSES" >> {err_file} 2>&1 && '
            f"cat {csv_file} || "
            f'{{ echo "{ERROR_SENTINEL}"; cat {err_file}; }}; '
            f"rm -f {exec_file} {csv_file} {err_file}"
        )
        return ["sh", "-c", script]

    async def _get_pod_name(self, namespace: str, service_name: str) -> str | None:
        """Find a running pod for the given service."""
        try:
            # First try exact label match
            pods = await self._core.list_namespaced_pod(
                namespace,
                label_selector=f"app={service_name}",
            )
            if not pods.items:
                # Fallback to service name in pod name if label doesn't match
                pods = await self._core.list_namespaced_pod(namespace)
                for pod in pods.items:
                    phase = pod.status.phase if pod.status else "Unknown"
                    if service_name in pod.metadata.name and phase == "Running":
                        return pod.metadata.name
                return None

            for pod in pods.items:
                phase = pod.status.phase if pod.status else "Unknown"
                if phase == "Running":
                    return pod.metadata.name
            return None
        except RuntimeError:
            return None
        except Exception as e:
            logger.error("Exception in _get_pod_name: %s", e, exc_info=True)
            return None

    async def _exec_in_pod(
        self, namespace: str, pod_name: str, command: list[str], container_name: str | None = None
    ) -> str:
        """Execute a command in a pod and return the output with retries."""
        logger.debug(
            "Executing in pod=%s container=%s command=%s", pod_name, container_name, command
        )

        max_retries = 3
        retry_delay = 1

        for attempt in range(max_retries):
            try:
                async with self._exec_semaphore:
                    async with WsApiClient() as ws:
                        api = k8s_client.CoreV1Api(ws)
                        return await api.connect_get_namespaced_pod_exec(
                        pod_name,
                        namespace,
                        container=container_name,  # type: ignore
                        command=command,  # type: ignore
                        stderr=True,
                        stdin=False,
                        stdout=True,
                        tty=False,
                        _preload_content=True,
                    )
            except RuntimeError:
                raise  # Don't retry if session is closed, we're likely shutting down
            except Exception as e:
                if attempt < max_retries - 1:
                    logger.warning(
                        "Attempt %d failed for exec in pod %s: %s. Retrying in %ds...",
                        attempt + 1,
                        pod_name,
                        e,
                        retry_delay,
                    )
                    await asyncio.sleep(retry_delay)
                    retry_delay *= 2  # Exponential backoff
                else:
                    logger.error(
                        "All %d attempts failed for exec in pod %s: %s", max_retries, pod_name, e
                    )
                    raise

        return ""  # Should not reach here

    async def _get_containers_in_pod(self, namespace: str, pod_name: str) -> list[str]:
        pod = await self._core.read_namespaced_pod(pod_name, namespace)
        return [container.name for container in pod.spec.containers]

    @staticmethod
    def _filter_out_istio_containers(containers: list[str]) -> str | None:
        for c in containers:
            if "istio" in c:
                continue
            return c
        return None

    def _parse_jacoco_csv(
        self, csv_content: str, timestamp: float, service_name: str
    ) -> CodeCoverageSample | None:
        """Parse JaCoCo CSV content and compute coverage percentages."""
        lines = csv_content.strip().splitlines()
        header_at = next(
            (i for i, line in enumerate(lines) if line.startswith(CSV_HEADER_PREFIX)), None
        )
        if header_at is None:
            return None

        f = io.StringIO("\n".join(lines[header_at:]))
        reader = csv.DictReader(f)

        missed_branches = 0
        covered_branches = 0
        missed_lines = 0
        covered_lines = 0
        missed_methods = 0
        covered_methods = 0

        rows_parsed = 0
        for row in reader:
            try:
                missed_branches += int(row["BRANCH_MISSED"])
                covered_branches += int(row["BRANCH_COVERED"])
                missed_lines += int(row["LINE_MISSED"])
                covered_lines += int(row["LINE_COVERED"])
                missed_methods += int(row["METHOD_MISSED"])
                covered_methods += int(row["METHOD_COVERED"])
                rows_parsed += 1
            except (ValueError, KeyError) as e:
                logger.debug("Skipping malformed JaCoCo CSV row %s: %s", row, e)
                continue

        # No usable data rows (empty file, header only, or all rows malformed): report
        # "no sample" rather than a misleading all-zero coverage point.
        if rows_parsed == 0:
            return None

        return CodeCoverageSample(
            covered_branches=covered_branches,
            missed_branches=missed_branches,
            covered_lines=covered_lines,
            missed_lines=missed_lines,
            covered_methods=covered_methods,
            missed_methods=missed_methods,
            timestamp=timestamp,
            service_name=service_name,
        )
