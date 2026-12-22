import gzip
from unittest.mock import AsyncMock, MagicMock

import pytest

from restberus.server.telemetry.pod_log_collector import PodLogCollector, PodLogCursor
from tests._fixtures.settings import default_settings


@pytest.fixture
def mock_core_api():
    return AsyncMock()


@pytest.fixture
def collector(mock_core_api):
    return PodLogCollector(default_settings(), mock_core_api)


def _container(name):
    c = MagicMock()
    c.name = name
    return c


def _status(name, restart_count=0, waiting=False):
    s = MagicMock()
    s.name = name
    s.restart_count = restart_count
    s.state = MagicMock()
    s.state.waiting = MagicMock() if waiting else None
    s.state.running = None if waiting else MagicMock()
    s.state.terminated = None
    return s


def _pod(pod_name, labels, containers, statuses=None, uid="uid-1"):
    pod = MagicMock()
    pod.metadata.name = pod_name
    pod.metadata.uid = uid
    pod.metadata.labels = labels
    pod.spec.containers = [_container(c) for c in containers]
    pod.status.container_statuses = (
        statuses if statuses is not None else [_status(c) for c in containers]
    )
    return pod


def _sut_pod(service="svc-a", pod_name=None, statuses=None, uid="uid-1"):
    return _pod(
        pod_name or f"{service}-abc123",
        {"app": service},
        [service, "istio-proxy"],
        statuses=statuses,
        uid=uid,
    )


def _tool_pod(pod_name="tool-restler-x1", statuses=None):
    return _pod(
        pod_name,
        {"app.kubernetes.io/managed-by": "restberus", "restberus/tool": "restler"},
        ["tool"],
        statuses=statuses,
    )


def _mongo_pod(service="svc-a"):
    return _pod(f"{service}-mongo-0", {"app": f"{service}-mongo"}, ["mongodb"])


def _set_pods(mock_core_api, *pods):
    mock_core_api.list_namespaced_pod.return_value = MagicMock(items=list(pods))


def _read(path):
    with gzip.open(path, "rt") as f:
        return f.read()


LINE1 = "2026-07-22T10:00:00.100000000Z first line\n"
LINE2 = "2026-07-22T10:00:01.200000000Z second line\n"
LINE3 = "2026-07-22T10:00:02.300000000Z third line\n"


async def test_collects_app_container_to_gzip_file(collector, mock_core_api, tmp_path):
    _set_pods(mock_core_api, _sut_pod("svc-a"))
    mock_core_api.read_namespaced_pod_log.return_value = LINE1 + LINE2

    cursors: dict[str, PodLogCursor] = {}
    await collector.collect("ns", tmp_path, cursors)

    assert _read(tmp_path / "svc-a.log.gz") == LINE1 + LINE2
    kwargs = mock_core_api.read_namespaced_pod_log.call_args.kwargs
    assert kwargs["container"] == "svc-a"
    assert kwargs["timestamps"] is True
    assert "since_seconds" not in kwargs
    assert cursors["svc-a"].last_ts == "2026-07-22T10:00:01.200000Z"


async def test_excludes_mongo_and_sidecar_containers(collector, mock_core_api, tmp_path):
    _set_pods(mock_core_api, _sut_pod("svc-a"), _mongo_pod("svc-a"))
    mock_core_api.read_namespaced_pod_log.return_value = LINE1

    await collector.collect("ns", tmp_path, {})

    containers = [
        c.kwargs["container"] for c in mock_core_api.read_namespaced_pod_log.call_args_list
    ]
    assert containers == ["svc-a"]
    assert list(tmp_path.glob("*mongo*")) == []


async def test_collects_tool_pod_with_per_pod_file(collector, mock_core_api, tmp_path):
    _set_pods(mock_core_api, _tool_pod("tool-restler-x1"))
    mock_core_api.read_namespaced_pod_log.return_value = LINE1

    await collector.collect("ns", tmp_path, {})

    assert _read(tmp_path / "tool-tool-restler-x1.log.gz") == LINE1
    kwargs = mock_core_api.read_namespaced_pod_log.call_args.kwargs
    assert kwargs["container"] == "tool"


async def test_second_collect_dedupes_overlapping_lines(collector, mock_core_api, tmp_path):
    _set_pods(mock_core_api, _sut_pod("svc-a"))
    cursors: dict[str, PodLogCursor] = {}

    mock_core_api.read_namespaced_pod_log.return_value = LINE1 + LINE2
    await collector.collect("ns", tmp_path, cursors)

    # Overlapping window: LINE2 was already written, only LINE3 is new.
    mock_core_api.read_namespaced_pod_log.return_value = LINE2 + LINE3
    await collector.collect("ns", tmp_path, cursors)

    assert _read(tmp_path / "svc-a.log.gz") == LINE1 + LINE2 + LINE3
    kwargs = mock_core_api.read_namespaced_pod_log.call_args.kwargs
    assert isinstance(kwargs["since_seconds"], int)
    assert kwargs["since_seconds"] > 0


async def test_variable_width_fractions_ordered_correctly(collector, mock_core_api, tmp_path):
    # ".5Z" must sort as .500000000, i.e. AFTER .123456789 of the same second.
    short = "2026-07-22T10:00:00.5Z short fraction\n"
    long = "2026-07-22T10:00:00.123456789Z long fraction\n"
    _set_pods(mock_core_api, _sut_pod("svc-a"))
    cursors: dict[str, PodLogCursor] = {}

    mock_core_api.read_namespaced_pod_log.return_value = long + short
    await collector.collect("ns", tmp_path, cursors)

    # A re-delivered "long" line is older than the cursor and must be dropped.
    mock_core_api.read_namespaced_pod_log.return_value = long
    await collector.collect("ns", tmp_path, cursors)

    assert _read(tmp_path / "svc-a.log.gz") == long + short
    assert cursors["svc-a"].last_ts == "2026-07-22T10:00:00.500000Z"


async def test_untimestamped_lines_inherit_previous_decision(collector, mock_core_api, tmp_path):
    _set_pods(mock_core_api, _sut_pod("svc-a"))
    cursors: dict[str, PodLogCursor] = {}

    mock_core_api.read_namespaced_pod_log.return_value = LINE1
    await collector.collect("ns", tmp_path, cursors)

    # LINE1 is stale (dropped) and drags its continuation with it; LINE2's is kept.
    continuation_old = "  at old.Frame(Old.java:1)\n"
    continuation_new = "  at new.Frame(New.java:2)\n"
    mock_core_api.read_namespaced_pod_log.return_value = (
        LINE1 + continuation_old + LINE2 + continuation_new
    )
    await collector.collect("ns", tmp_path, cursors)

    assert _read(tmp_path / "svc-a.log.gz") == LINE1 + LINE2 + continuation_new


async def test_restart_triggers_previous_pull_and_dedupes(collector, mock_core_api, tmp_path):
    pod = _sut_pod("svc-a")
    _set_pods(mock_core_api, pod)
    cursors: dict[str, PodLogCursor] = {}

    mock_core_api.read_namespaced_pod_log.return_value = LINE1
    await collector.collect("ns", tmp_path, cursors)

    pod.status.container_statuses = [_status("svc-a", restart_count=1), _status("istio-proxy")]

    async def read_log(**kwargs):
        if kwargs.get("previous"):
            return LINE1 + LINE2  # dead instance's full log; LINE1 already on disk
        return LINE3  # new instance

    mock_core_api.read_namespaced_pod_log.side_effect = read_log
    await collector.collect("ns", tmp_path, cursors)

    assert _read(tmp_path / "svc-a.log.gz") == LINE1 + LINE2 + LINE3
    assert cursors["svc-a"].restart_count == 1


async def test_crashloop_waiting_container_still_pulls_previous(collector, mock_core_api, tmp_path):
    """In CrashLoopBackOff (waiting, restarts grew) the dead instance's tail is captured."""
    pod = _sut_pod(
        "svc-a",
        statuses=[_status("svc-a", restart_count=2, waiting=True), _status("istio-proxy")],
    )
    _set_pods(mock_core_api, pod)

    async def read_log(**kwargs):
        assert kwargs.get("previous"), "only the previous instance's log is readable while waiting"
        return LINE1

    mock_core_api.read_namespaced_pod_log.side_effect = read_log
    cursors: dict[str, PodLogCursor] = {}
    await collector.collect("ns", tmp_path, cursors)

    assert _read(tmp_path / "svc-a.log.gz") == LINE1
    assert mock_core_api.read_namespaced_pod_log.call_count == 1


async def test_pod_uid_change_resets_restart_tracking(collector, mock_core_api, tmp_path):
    _set_pods(mock_core_api, _sut_pod("svc-a", uid="uid-old"))
    cursors: dict[str, PodLogCursor] = {}
    mock_core_api.read_namespaced_pod_log.return_value = LINE1
    await collector.collect("ns", tmp_path, cursors)
    cursors["svc-a"].restart_count = 3  # pretend the old pod had restarted

    _set_pods(mock_core_api, _sut_pod("svc-a", uid="uid-new"))
    mock_core_api.read_namespaced_pod_log.reset_mock()
    mock_core_api.read_namespaced_pod_log.return_value = LINE2
    await collector.collect("ns", tmp_path, cursors)

    # No previous= pull against the fresh pod (its restart_count 0 is not a delta).
    assert all(
        not c.kwargs.get("previous") for c in mock_core_api.read_namespaced_pod_log.call_args_list
    )
    assert cursors["svc-a"].restart_count == 0
    assert _read(tmp_path / "svc-a.log.gz") == LINE1 + LINE2


async def test_never_started_container_is_skipped(collector, mock_core_api, tmp_path):
    pod = _tool_pod(statuses=[_status("tool", waiting=True)])
    _set_pods(mock_core_api, pod)

    await collector.collect("ns", tmp_path, {})

    mock_core_api.read_namespaced_pod_log.assert_not_called()
    assert list(tmp_path.iterdir()) == []


async def test_per_pod_failure_is_isolated(collector, mock_core_api, tmp_path):
    _set_pods(mock_core_api, _sut_pod("svc-a"), _sut_pod("svc-b"))

    async def read_log(**kwargs):
        if kwargs["container"] == "svc-a":
            raise RuntimeError("boom")
        return LINE1

    mock_core_api.read_namespaced_pod_log.side_effect = read_log
    await collector.collect("ns", tmp_path, {})

    assert _read(tmp_path / "svc-b.log.gz") == LINE1
    assert not (tmp_path / "svc-a.log.gz").exists()


async def test_list_failure_returns_without_raising(collector, mock_core_api, tmp_path):
    mock_core_api.list_namespaced_pod.side_effect = RuntimeError("api down")

    await collector.collect("ns", tmp_path, {})

    assert list(tmp_path.iterdir()) == []


async def test_size_cap_stops_collection(mock_core_api, tmp_path):
    settings = default_settings(pod_log_max_bytes_per_container=1024)
    collector = PodLogCollector(settings, mock_core_api)
    _set_pods(mock_core_api, _sut_pod("svc-a"))
    big = "2026-07-22T10:00:00.100000000Z " + "x" * 2000 + "\n"
    mock_core_api.read_namespaced_pod_log.return_value = big

    cursors: dict[str, PodLogCursor] = {}
    await collector.collect("ns", tmp_path, cursors)
    assert cursors["svc-a"].capped is True

    mock_core_api.read_namespaced_pod_log.reset_mock()
    await collector.collect("ns", tmp_path, cursors)
    mock_core_api.read_namespaced_pod_log.assert_not_called()


async def test_appends_are_readable_as_single_gzip_stream(collector, mock_core_api, tmp_path):
    """Each poll appends a gzip member; standard readers must see one concatenated stream."""
    _set_pods(mock_core_api, _sut_pod("svc-a"))
    cursors: dict[str, PodLogCursor] = {}

    for text in (LINE1, LINE2, LINE3):
        mock_core_api.read_namespaced_pod_log.return_value = text
        await collector.collect("ns", tmp_path, cursors)

    assert _read(tmp_path / "svc-a.log.gz") == LINE1 + LINE2 + LINE3


# --- Non-UTC (numeric-offset) kubelet timestamps ---

# Kubelet timestamps on non-UTC hosts carry a numeric offset rather than "Z".
OFF1 = "2026-07-22T12:00:00.100000000+02:00 offset first line\n"  # 10:00:00.100000Z
OFF2 = "2026-07-22T12:00:01.200000000+02:00 offset second line\n"  # 10:00:01.200000Z
ZSEC = "2026-07-22T10:00:01.300000000Z z-second line\n"  # 10:00:01.300000Z (sits between OFF1/OFF2)
OFF3 = "2026-07-22T12:00:02.100000000+02:00 offset third line\n"  # 10:00:02.100000Z


async def test_offset_timestamps_are_collected(collector, mock_core_api, tmp_path):
    """Numeric-offset lines must not be silently dropped (the non-UTC host bug)."""
    _set_pods(mock_core_api, _sut_pod("svc-a"))
    mock_core_api.read_namespaced_pod_log.return_value = OFF1 + OFF2

    cursors: dict[str, PodLogCursor] = {}
    await collector.collect("ns", tmp_path, cursors)

    assert _read(tmp_path / "svc-a.log.gz") == OFF1 + OFF2
    assert cursors["svc-a"].last_ts == "2026-07-22T10:00:01.200000Z"


async def test_mixed_z_and_offset_lines_dedupe(collector, mock_core_api, tmp_path):
    """A log mixing Z and offset timestamps must still dedupe in chronological order."""
    _set_pods(mock_core_api, _sut_pod("svc-a"))
    cursors: dict[str, PodLogCursor] = {}

    mock_core_api.read_namespaced_pod_log.return_value = OFF1 + ZSEC
    await collector.collect("ns", tmp_path, cursors)
    assert cursors["svc-a"].last_ts == "2026-07-22T10:00:01.300000Z"

    # ZSEC is re-delivered (stale); OFF3 (10:00:02Z) is newer than the cursor.
    mock_core_api.read_namespaced_pod_log.return_value = ZSEC + OFF3
    await collector.collect("ns", tmp_path, cursors)

    assert _read(tmp_path / "svc-a.log.gz") == OFF1 + ZSEC + OFF3
    assert cursors["svc-a"].last_ts == "2026-07-22T10:00:02.100000Z"


async def test_offset_without_fraction_and_colonless(collector, mock_core_api, tmp_path):
    _set_pods(mock_core_api, _sut_pod("svc-a"))
    lines = "2026-07-22T12:00:00+02:00 no frac\n" + "2026-07-22T12:00:01+0200 no colon\n"
    mock_core_api.read_namespaced_pod_log.return_value = lines

    cursors: dict[str, PodLogCursor] = {}
    await collector.collect("ns", tmp_path, cursors)

    assert _read(tmp_path / "svc-a.log.gz") == lines
    assert cursors["svc-a"].last_ts == "2026-07-22T10:00:01.000000Z"


async def test_restart_previous_pull_with_offset_timestamps(collector, mock_core_api, tmp_path):
    """The pt01 scenario: a crash captured via the dead instance's log, with offset TZs."""
    pod = _sut_pod("svc-a")
    _set_pods(mock_core_api, pod)
    cursors: dict[str, PodLogCursor] = {}

    mock_core_api.read_namespaced_pod_log.return_value = OFF1
    await collector.collect("ns", tmp_path, cursors)

    pod.status.container_statuses = [_status("svc-a", restart_count=1), _status("istio-proxy")]

    prev_crash = "2026-07-22T11:59:59.000000000+02:00 crash boom\n"  # 09:59:59Z, older -> dropped
    live = "2026-07-22T12:00:05.000000000+02:00 recovered line\n"  # 10:00:05Z, new

    async def read_log(**kwargs):
        if kwargs.get("previous"):
            return OFF1 + prev_crash  # dead instance's log; OFF1 already on disk
        return live

    mock_core_api.read_namespaced_pod_log.side_effect = read_log
    await collector.collect("ns", tmp_path, cursors)

    assert _read(tmp_path / "svc-a.log.gz") == OFF1 + live
    assert cursors["svc-a"].restart_count == 1
