import asyncio
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass

from kubernetes_asyncio import client as k8s_client

from restberus.server.config import Settings
from restberus.server.deployment.deployment_config import CoverageProviderName
from restberus.server.telemetry.telemetry import CodeCoverageSample

logger = logging.getLogger(__name__)

__all__ = [
    "CodeCoverageProvider",
    "CodeCoverageCollector",
    "CoverageTarget",
    "CoverageCollectionError",
    "CoveragePreflightError",
]

COVERAGE_PROVIDER_LABEL = "restberus/coverage-provider"


class CoverageCollectionError(Exception):
    """A coverage target could not produce a report."""


class CoveragePreflightError(Exception):
    """One or more coverage targets failed preflight, so the run cannot be trusted."""


@dataclass(frozen=True, slots=True)
class CoverageTarget:
    """A service discovered via the coverage-provider pod label."""

    service_name: str
    provider: CoverageProviderName


class CodeCoverageProvider(ABC):
    """Abstract base class for code coverage providers (e.g., JaCoCo, Coverage.py)."""

    @property
    @abstractmethod
    def name(self) -> CoverageProviderName:
        """Get the unique name of the coverage provider."""
        pass

    @abstractmethod
    async def collect(
        self, namespace: str, service_name: str, timestamp: float | None = None
    ) -> CodeCoverageSample | None:
        """Collect coverage metrics from the specified service.

        Args:
            namespace: Kubernetes namespace.
            service_name: Name of the service.
            timestamp: Optional shared cycle timestamp.

        Returns:
            CodeCoverageSample or None if collection fails.
        """
        pass

    @abstractmethod
    async def preflight(self, namespace: str, service_name: str) -> str:
        """Verify the service can produce coverage, before the run starts.

        Returns a short description of the provider setup it resolved (for logging).

        Raises:
            CoverageCollectionError: if the service cannot produce a usable report.
        """
        pass


class CodeCoverageCollector:
    """Orchestrates code coverage collection using specific providers."""

    def __init__(self, settings: Settings, core_api: k8s_client.CoreV1Api) -> None:
        self.settings = settings
        self._core = core_api
        self._providers: dict[str, CodeCoverageProvider] = {}

    def register_provider(self, provider: CodeCoverageProvider) -> None:
        """Register a coverage provider."""
        self._providers[provider.name] = provider

    async def discover_targets(self, namespace: str) -> list[CoverageTarget]:
        """Return distinct (service_name, provider) pairs from labeled pods.

        Raises:
            CoverageCollectionError: if the pods cannot be listed. An empty list has to
            keep meaning "this SUT is not instrumented"; if a failed listing returned one
            too, a transient API error would silently downgrade an instrumented run to a
            no-coverage one that still reports success.
        """
        try:
            pods = await self._core.list_namespaced_pod(
                namespace, label_selector=COVERAGE_PROVIDER_LABEL
            )
        except Exception as e:
            raise CoverageCollectionError(
                f"Could not list coverage-labeled pods in {namespace}: {e}"
            ) from e

        seen: dict[str, CoverageTarget] = {}
        for pod in pods.items:
            labels = pod.metadata.labels or {}
            app_name = labels.get("app")
            provider_value = labels.get(COVERAGE_PROVIDER_LABEL)
            if not app_name or not provider_value:
                continue
            try:
                provider_name = CoverageProviderName(provider_value)
            except ValueError as e:
                raise CoverageCollectionError(
                    f"Pod {pod.metadata.name} is labeled with unknown coverage provider "
                    f"{provider_value!r}; known providers: "
                    f"{', '.join(p.value for p in CoverageProviderName)}"
                ) from e
            if app_name not in seen:
                seen[app_name] = CoverageTarget(service_name=app_name, provider=provider_name)

        targets = list(seen.values())
        return targets

    async def preflight(self, namespace: str) -> list[CoverageTarget]:
        """Check every discovered target can report coverage; return the targets.

        A target that cannot report would otherwise contribute nothing but zeros for the
        whole run, and the run would look successful. Failing here instead lets the caller
        abandon the run before any tool time is spent on it.

        Raises:
            CoveragePreflightError: if the targets cannot be discovered, or any of them
            fails to report coverage.
        """
        if not self.settings.coverage_enabled:
            return []

        try:
            targets = await self.discover_targets(namespace)
        except CoverageCollectionError as e:
            raise CoveragePreflightError(str(e)) from e

        if not targets:
            return targets

        results = await asyncio.gather(
            *(self._preflight_target(namespace, target) for target in targets),
            return_exceptions=True,
        )

        failures = [str(r) for r in results if isinstance(r, BaseException)]
        if failures:
            raise CoveragePreflightError(
                f"{len(failures)}/{len(targets)} coverage target(s) cannot report coverage: "
                + " | ".join(failures)
            )

        return targets

    async def _preflight_target(self, namespace: str, target: CoverageTarget) -> str:
        provider = self._providers.get(target.provider)
        if not provider:
            raise CoverageCollectionError(
                f"Provider {target.provider} is not registered, but pods for "
                f"'{target.service_name}' are labeled with it"
            )
        return await provider.preflight(namespace, target.service_name)

    async def collect(
        self,
        namespace: str,
        service_name: str,
        provider_type: CoverageProviderName,
        timestamp: float | None = None,
    ) -> CodeCoverageSample | None:
        """Collect coverage using the specified provider."""
        if not self.settings.coverage_enabled:
            return None

        provider = self._providers.get(provider_type)
        if not provider:
            logger.error("Provider %s not registered", provider_type)
            return None

        return await provider.collect(namespace, service_name, timestamp=timestamp)
