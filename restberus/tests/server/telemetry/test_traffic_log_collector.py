import base64
import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from restberus.server.telemetry.telemetry import TrafficCursor
from restberus.server.telemetry.traffic_log_collector import TrafficLogCollector
from tests._fixtures.settings import default_settings


@pytest.fixture
def mock_core_api():
    return AsyncMock()


@pytest.fixture
def collector(mock_core_api):
    return TrafficLogCollector(default_settings(), mock_core_api)


@pytest.fixture(autouse=True)
def _stub_pod_list(mock_core_api):
    pod = MagicMock()
    pod.metadata.name = "pod-1"
    mock_core_api.list_namespaced_pod.return_value = MagicMock(items=[pod])


def _record(
    seq,
    *,
    method="GET",
    path="/api/v1",
    status=200,
    body=b"hello",
    trace_id=None,
    request_id="req-1",
):
    return {
        "seq": seq,
        "method": method,
        "path": path,
        "status": status,
        "res_body": base64.b64encode(body).decode(),
        "ts": 1779865858.5,
        "trace_id": trace_id,
        "truncated": False,
        "request_id": request_id,
    }


def _resp(epoch, records):
    return {"epoch": epoch, "records": records}


async def test_collect_success(collector, mock_core_api):
    mock_core_api.api_client.call_api.return_value = _resp("e1", [_record(1)])

    entries, cursor, warnings = await collector.collect("test-ns", "test-service", None)

    assert len(entries) == 1
    entry = entries[0]
    assert entry.method == "GET"
    assert entry.res_body == "hello"
    assert entry.service_name == "test-service"
    assert entry.timestamp == 1779865858.5
    assert cursor == TrafficCursor(epoch="e1", seq=1)
    assert warnings == []


async def test_collect_decodes_trace_id_and_status(collector, mock_core_api):
    mock_core_api.api_client.call_api.return_value = _resp(
        "e1",
        [_record(7, method="POST", path="/api/v2", status=500, body=b"error", trace_id="abc-123")],
    )

    _, cursor, _ = await collector.collect("test-ns", "test-service", None)

    assert cursor == TrafficCursor(epoch="e1", seq=7)


async def test_collect_sends_after_cursor_and_advances(collector, mock_core_api):
    mock_core_api.api_client.call_api.return_value = _resp("e1", [_record(5)])

    prev = TrafficCursor(epoch="e1", seq=4)
    _, cursor, _ = await collector.collect("test-ns", "test-service", prev)

    assert cursor == TrafficCursor(epoch="e1", seq=5)
    _, kwargs = mock_core_api.api_client.call_api.call_args
    assert ("after", "4") in kwargs["query_params"]


async def test_collect_empty_keeps_cursor(collector, mock_core_api):
    mock_core_api.api_client.call_api.return_value = _resp("e1", [])

    prev = TrafficCursor(epoch="e1", seq=9)
    _, cursor, _ = await collector.collect("test-ns", "test-service", prev)

    assert cursor == TrafficCursor(epoch="e1", seq=9)


async def test_collect_parses_json_string_response(collector, mock_core_api):
    mock_core_api.api_client.call_api.return_value = json.dumps(_resp("e1", [_record(2)]))

    entries, cursor, _ = await collector.collect("test-ns", "test-service", None)

    assert len(entries) == 1
    assert cursor == TrafficCursor(epoch="e1", seq=2)


async def test_collect_advances_past_malformed_record(collector, mock_core_api):
    mock_core_api.api_client.call_api.return_value = _resp(
        "e1", [_record(1), {"seq": 2, "method": "GET"}]
    )

    entries, cursor, _ = await collector.collect("test-ns", "test-service", None)

    assert [e.path for e in entries] == ["/api/v1"]
    assert cursor == TrafficCursor(epoch="e1", seq=2)


async def test_collect_resets_cursor_on_epoch_change(collector, mock_core_api, caplog):
    mock_core_api.api_client.call_api.side_effect = [
        _resp("new", []),
        _resp("new", [_record(1), _record(2)]),
    ]

    prev = TrafficCursor(epoch="old", seq=50)
    with caplog.at_level("WARNING"):
        entries, cursor, warnings = await collector.collect("test-ns", "test-service", prev)

    assert len(entries) == 2
    assert cursor == TrafficCursor(epoch="new", seq=2)
    second_call = mock_core_api.api_client.call_api.call_args_list[1]
    assert ("after", "0") in second_call.kwargs["query_params"]
    assert any("restarted" in r.message for r in caplog.records)


async def test_collect_emits_sidecar_restart_warning(collector, mock_core_api):
    mock_core_api.api_client.call_api.side_effect = [
        _resp("new", []),
        _resp("new", [_record(1)]),
    ]

    prev = TrafficCursor(epoch="old", seq=50)
    _, _, warnings = await collector.collect("test-ns", "test-service", prev)

    assert len(warnings) == 1
    w = warnings[0]
    assert w.pod_name == "pod-1"
    assert w.namespace == "test-ns"
    assert w.old_epoch == "old"
    assert w.new_epoch == "new"


async def test_collect_isolates_pod_failure(collector, mock_core_api):
    mock_core_api.api_client.call_api.side_effect = RuntimeError("boom")

    entries, cursor, warnings = await collector.collect("test-ns", "test-service", None)

    assert entries == []
    assert cursor is None
    assert warnings == []


async def test_collect_skips_unexpected_response_type(collector, mock_core_api):
    mock_core_api.api_client.call_api.return_value = 123

    entries, cursor, warnings = await collector.collect("test-ns", "test-service", None)

    assert entries == []
    assert cursor is None
    assert warnings == []


# --- istio 503 noise filtering ------------------------------------------------


def _istio_rec():
    """Produce a raw record representing an Istio upstream-connect-error 503."""
    body = "upstream connect error or disconnect/reset before headers. reset reason: connection failure"
    return _record(1, status=503, body=body.encode())


def test_record_to_entry_filters_istio_503():
    istio = _istio_rec()
    assert TrafficLogCollector._record_to_entry(istio, "svc") is None


def test_record_to_entry_keeps_real_503():
    """A 503 whose body is NOT the Istio noise message must survive."""
    rec = _record(1, status=503, body=b"service genuinely unavailable")
    entry = TrafficLogCollector._record_to_entry(rec, "svc")
    assert entry is not None
    assert entry.status == 503
    assert entry.res_body == "service genuinely unavailable"


def test_record_to_entry_keeps_non_503_with_istio_body():
    """A non-503 status whose body happens to match is NOT filtered."""
    body = b"upstream connect error or disconnect/reset before headers"
    rec = _record(1, status=502, body=body)
    entry = TrafficLogCollector._record_to_entry(rec, "svc")
    assert entry is not None
    assert entry.status == 502
