from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from kubernetes_asyncio.client import ApiException

from restberus.server.deployment.k8s_waiter import K8sWaiter
from restberus.server.errors import DeploymentError, DeploymentTimeoutError
from tests._fixtures.settings import default_settings


@pytest.fixture
def waiter():
    core_api = AsyncMock()
    return K8sWaiter(
        default_settings(deployment_timeout_seconds=60, readiness_poll_seconds=1), core_api
    )


async def test_wait_until_ready_success(waiter):
    # Mock pod status
    mock_pod = MagicMock()
    mock_pod.metadata.name = "pod-1"
    mock_pod.status.phase = "Running"
    mock_pod.status.conditions = [MagicMock(type="Ready", status="True")]
    mock_pod.status.container_statuses = [MagicMock(name="c1", ready=True)]
    mock_pod.status.init_container_statuses = []
    mock_pod.spec.init_containers = []

    waiter._core.list_namespaced_pod.return_value = MagicMock(items=[mock_pod])

    summaries = await waiter.wait_until_ready("ns")
    assert len(summaries) == 1
    assert summaries[0].ready is True


async def test_wait_until_ready_timeout(waiter):
    # Mock pod status to NOT ready
    mock_pod = MagicMock()
    mock_pod.metadata.name = "pod-1"
    mock_pod.status.phase = "Pending"
    mock_pod.status.conditions = [MagicMock(type="Ready", status="False")]
    mock_pod.status.container_statuses = [MagicMock(name="c1", ready=False)]
    mock_pod.status.init_container_statuses = []
    mock_pod.spec.init_containers = []

    waiter._core.list_namespaced_pod.return_value = MagicMock(items=[mock_pod])

    # We need to limit the loop
    waiter.settings.deployment_timeout_seconds = 2

    with patch("asyncio.sleep", return_value=None):
        with pytest.raises(DeploymentTimeoutError):
            await waiter.wait_until_ready("ns")


async def test_create_namespace(waiter):
    await waiter.create_namespace("ns", {"label": "value"})
    assert waiter._core.create_namespace.called


async def test_ensure_namespace_conflict(waiter):
    waiter._core.create_namespace.side_effect = ApiException(status=409)
    with pytest.raises(DeploymentError):
        await waiter.create_namespace("ns", {})


async def test_discover_service_endpoints(waiter):
    mock_svc = MagicMock()
    mock_svc.metadata.name = "svc-1"
    mock_svc.spec.type = "ClusterIP"
    mock_svc.spec.cluster_ip = "1.2.3.4"
    mock_svc.spec.ports = [MagicMock(port=80)]

    waiter._core.list_namespaced_service.return_value = MagicMock(items=[mock_svc])

    endpoints = await waiter.discover_service_endpoints("ns")
    assert len(endpoints) == 1
    assert endpoints[0].service_name == "svc-1"
    assert "svc-1.ns.svc.cluster.local" in endpoints[0].url


async def test_wait_for_http_readiness_success(waiter):
    # Mock call_api to succeed
    waiter._core.api_client.call_api = AsyncMock()

    await waiter.wait_for_http_readiness("ns", "svc", 80)
    assert waiter._core.api_client.call_api.called


async def test_wait_for_http_readiness_retry_success(waiter):
    # First call fails with 503, second succeeds
    waiter._core.api_client.call_api = AsyncMock(side_effect=[ApiException(status=503), None])

    with patch("asyncio.sleep", return_value=None):
        await waiter.wait_for_http_readiness("ns", "svc", 80)

    assert waiter._core.api_client.call_api.call_count == 2


def _container_status(name, restart_count):
    cs = MagicMock(restart_count=restart_count)
    cs.name = name  # name= in the constructor sets the mock's own name, not the attr
    return cs


async def test_get_restarted_app_containers_reports_only_app(waiter):
    # App container restarted; istio and capture sidecars also restarted but must be ignored.
    pod = MagicMock()
    pod.metadata.name = "pod-1"
    pod.spec.init_containers = []
    pod.status.container_statuses = [
        _container_status("my-service", 2),
        _container_status("istio-proxy", 9),
        _container_status("traffic-proxy", 4),
    ]
    waiter._core.list_namespaced_pod.return_value = MagicMock(items=[pod])

    restarted = await waiter.get_restarted_app_containers("ns", label_selector="x")

    assert restarted == [("pod-1", "my-service", 2)]


async def test_get_restarted_app_containers_none_when_no_restarts(waiter):
    pod = MagicMock()
    pod.metadata.name = "pod-1"
    pod.spec.init_containers = []
    pod.status.container_statuses = [_container_status("my-service", 0)]
    waiter._core.list_namespaced_pod.return_value = MagicMock(items=[pod])

    restarted = await waiter.get_restarted_app_containers("ns", label_selector="x")

    assert restarted == []
