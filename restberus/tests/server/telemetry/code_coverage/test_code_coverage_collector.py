from unittest.mock import AsyncMock, MagicMock

import pytest

from restberus.server.deployment.deployment_config import CoverageProviderName
from restberus.server.telemetry.code_coverage.code_coverage_collector import (
    COVERAGE_PROVIDER_LABEL,
    CodeCoverageCollector,
    CodeCoverageProvider,
    CoverageCollectionError,
    CoveragePreflightError,
    CoverageTarget,
)
from restberus.server.telemetry.telemetry import CodeCoverageSample
from tests._fixtures.settings import default_settings


class MockProvider(CodeCoverageProvider):
    @property
    def name(self) -> CoverageProviderName:
        return CoverageProviderName.JACOCO

    async def collect(
        self, namespace: str, service_name: str, timestamp: float | None = None
    ) -> CodeCoverageSample | None:
        return CodeCoverageSample(
            covered_branches=5,
            missed_branches=5,
            covered_lines=6,
            missed_lines=4,
            covered_methods=7,
            missed_methods=3,
            timestamp=timestamp or 1620000000,
            service_name=service_name,
        )

    async def preflight(self, namespace: str, service_name: str) -> str:
        return "mock-provider"


@pytest.fixture
def collector():
    core_api = MagicMock()
    return CodeCoverageCollector(default_settings(coverage_enabled=True), core_api)


async def test_register_and_collect(collector):
    provider = MockProvider()
    collector.register_provider(provider)

    metrics = await collector.collect("ns", "svc", provider_type=CoverageProviderName.JACOCO)
    assert metrics is not None
    assert metrics.covered_lines == 6


async def test_collect_disabled(collector):
    collector.settings.coverage_enabled = False
    provider = MockProvider()
    collector.register_provider(provider)

    metrics = await collector.collect("ns", "svc", provider_type=CoverageProviderName.JACOCO)
    assert metrics is None


async def test_collect_unknown_provider(collector):
    metrics = await collector.collect("ns", "svc", provider_type="unknown")
    assert metrics is None


async def test_collect_exception(collector):
    provider = AsyncMock(spec=CodeCoverageProvider)
    type(provider).name = property(lambda self: CoverageProviderName.JACOCO)
    exc = Exception("Fail")
    provider.collect.side_effect = exc
    collector.register_provider(provider)

    with pytest.raises(Exception):
        await collector.collect("ns", "svc", provider_type=CoverageProviderName.JACOCO)


def _targets(*names) -> list[CoverageTarget]:
    return [
        CoverageTarget(service_name=name, provider=CoverageProviderName.JACOCO) for name in names
    ]


async def test_preflight_returns_the_discovered_targets(collector):
    collector.register_provider(MockProvider())
    collector.discover_targets = AsyncMock(return_value=_targets("svc"))

    assert await collector.preflight("ns") == _targets("svc")


async def test_preflight_skipped_when_coverage_disabled(collector):
    collector.settings.coverage_enabled = False
    provider = AsyncMock(spec=CodeCoverageProvider)
    type(provider).name = property(lambda self: CoverageProviderName.JACOCO)
    provider.preflight.side_effect = CoverageCollectionError("would fail")
    collector.register_provider(provider)
    collector.discover_targets = AsyncMock(return_value=_targets("svc"))

    assert await collector.preflight("ns") == []
    provider.preflight.assert_not_called()


def _pod(name: str, labels: dict[str, str]) -> MagicMock:
    pod = MagicMock()
    pod.metadata.name = name
    pod.metadata.labels = labels
    return pod


async def test_preflight_raises_when_targets_cannot_be_listed(collector):
    # A failed listing must not look like "this SUT has no instrumented pods": that would let
    # the run finish successfully having collected no coverage at all.
    collector.register_provider(MockProvider())
    collector._core.list_namespaced_pod = AsyncMock(side_effect=Exception("apiserver 500"))

    with pytest.raises(CoveragePreflightError, match="apiserver 500"):
        await collector.preflight("ns")


async def test_preflight_raises_on_a_pod_labeled_with_an_unknown_provider(collector):
    # The label says someone expects this pod's coverage collected; skipping it would report
    # zero coverage for the service on a run that still passes.
    collector.register_provider(MockProvider())
    collector._core.list_namespaced_pod = AsyncMock(
        return_value=MagicMock(
            items=[_pod("p1", {"app": "svc", COVERAGE_PROVIDER_LABEL: "cobertura"})]
        )
    )

    with pytest.raises(CoveragePreflightError, match="cobertura"):
        await collector.preflight("ns")


async def test_preflight_accepts_a_sut_with_no_instrumented_pods(collector):
    collector.register_provider(MockProvider())
    collector._core.list_namespaced_pod = AsyncMock(return_value=MagicMock(items=[]))

    assert await collector.preflight("ns") == []
