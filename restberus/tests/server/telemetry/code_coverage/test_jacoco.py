import logging
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from restberus.server.telemetry.code_coverage.code_coverage_collector import (
    CoverageCollectionError,
)
from restberus.server.telemetry.code_coverage.jacoco import (
    DEFAULT_CLASSFILES_DIR,
    DEFAULT_CLI_JAR,
    ERROR_SENTINEL,
    PREFLIGHT_ATTEMPTS,
    SETUP_MARKER,
    JacocoProvider,
)
from tests._fixtures.settings import default_settings

CSV_REPORT = """GROUP,PACKAGE,CLASS,INSTRUCTION_MISSED,INSTRUCTION_COVERED,BRANCH_MISSED,BRANCH_COVERED,LINE_MISSED,LINE_COVERED,COMPLEXITY_MISSED,COMPLEXITY_COVERED,METHOD_MISSED,METHOD_COVERED
default,com.test,TestClass,10,20,5,15,8,12,3,7,2,8
"""

CLI_0_8_12 = "/infrastructure/jacoco/org.jacoco.cli-0.8.12-nodeps.jar"


@pytest.fixture
def jacoco_provider():
    core_api = MagicMock()
    return JacocoProvider(default_settings(), core_api)


@pytest.fixture
def pod_provider(jacoco_provider):
    """A provider whose pod lookups are stubbed, so only the exec output matters."""
    jacoco_provider._get_pod_name = AsyncMock(return_value="pod-1")
    jacoco_provider._get_containers_in_pod = AsyncMock(return_value=["app"])
    jacoco_provider._exec_in_pod = AsyncMock()
    return jacoco_provider


def _setup_line(cli: str = DEFAULT_CLI_JAR, classfiles: str = DEFAULT_CLASSFILES_DIR) -> str:
    return f"{SETUP_MARKER}cli={cli} classfiles={classfiles}"


def test_parse_jacoco_csv_sums_metrics_into_a_sample(jacoco_provider):
    metrics = jacoco_provider._parse_jacoco_csv(CSV_REPORT, 1000, "test-service")
    assert metrics.covered_branches == 15
    assert metrics.missed_branches == 5
    assert metrics.covered_lines == 12
    assert metrics.missed_lines == 8
    assert metrics.covered_methods == 8
    assert metrics.missed_methods == 2
    assert metrics.timestamp == 1000
    assert metrics.service_name == "test-service"


def test_parse_jacoco_csv_returns_none_for_empty_content(jacoco_provider):
    assert jacoco_provider._parse_jacoco_csv("", 1000, "test-service") is None


def test_parse_jacoco_csv_returns_none_when_all_rows_are_malformed(jacoco_provider):
    csv_content = "header\ninvalid,row"
    metrics = jacoco_provider._parse_jacoco_csv(csv_content, 1000, "test-service")
    assert metrics is None


def test_report_command_takes_cli_and_classfiles_from_the_container_env(jacoco_provider):
    script = jacoco_provider._build_report_command("svc")[2]

    # The container names its own layout; restberus bakes in only the fallbacks.
    assert f'CLI="${{JACOCO_CLI:-{DEFAULT_CLI_JAR}}}"' in script
    assert f'CLASSES="${{JACOCO_CLASSFILES:-{DEFAULT_CLASSFILES_DIR}}}"' in script
    assert f'echo "{SETUP_MARKER}cli=$CLI classfiles=$CLASSES"' in script
    assert 'java -jar "$CLI" dump' in script
    assert 'java -jar "$CLI" report' in script
    assert '--classfiles "$CLASSES"' in script
    assert ERROR_SENTINEL in script


async def test_collect_returns_a_sample_on_success(pod_provider):
    pod_provider._exec_in_pod.return_value = f"{_setup_line()}\n{CSV_REPORT}"

    sample = await pod_provider.collect("ns", "svc", timestamp=1000)

    assert sample is not None
    assert sample.covered_lines == 12


async def test_collect_logs_jacocos_error_naming_the_setup_that_produced_it(pod_provider, caplog):
    pod_provider._exec_in_pod.return_value = (
        f"{_setup_line(cli=CLI_0_8_12, classfiles='/opt/classes/')}\n"
        f"{ERROR_SENTINEL}\n"
        "Error while analyzing Foo.class: Unsupported class file major version 65"
    )

    with caplog.at_level(logging.ERROR):
        assert await pod_provider.collect("ns", "flight-search") is None

    # JaCoCo's own complaint reaches the log, naming the jar and classes that produced it.
    assert "Unsupported class file major version 65" in caplog.text
    assert "flight-search" in caplog.text
    assert CLI_0_8_12 in caplog.text
    assert "/opt/classes/" in caplog.text


async def test_collect_warns_when_jacoco_reports_no_rows(pod_provider, caplog):
    header_only = CSV_REPORT.splitlines()[0]
    pod_provider._exec_in_pod.return_value = f"{_setup_line()}\n{header_only}"

    with caplog.at_level(logging.WARNING):
        assert await pod_provider.collect("ns", "svc") is None

    assert "no coverage rows" in caplog.text
    assert DEFAULT_CLASSFILES_DIR in caplog.text


async def test_preflight_returns_the_setup_the_container_resolved(pod_provider):
    pod_provider._exec_in_pod.return_value = (
        f"{_setup_line(cli=CLI_0_8_12, classfiles='/opt/classes/')}\n{CSV_REPORT}"
    )

    setup = await pod_provider.preflight("ns", "flight-search")

    assert setup == f"cli={CLI_0_8_12} classfiles=/opt/classes/"


async def test_preflight_recovers_from_a_transient_failure(pod_provider):
    # A JVM still warming up can fail its first dump; preflight should retry past that.
    failure = f"{_setup_line()}\n{ERROR_SENTINEL}\nAgent not yet started"
    success = f"{_setup_line()}\n{CSV_REPORT}"
    pod_provider._exec_in_pod.side_effect = [failure, success]

    with patch("asyncio.sleep", return_value=None):
        setup = await pod_provider.preflight("ns", "svc")

    assert setup == f"cli={DEFAULT_CLI_JAR} classfiles={DEFAULT_CLASSFILES_DIR}"
    assert pod_provider._exec_in_pod.call_count == 2


async def test_preflight_raises_after_persistent_no_usable_rows(pod_provider):
    header_only = CSV_REPORT.splitlines()[0]
    pod_provider._exec_in_pod.return_value = f"{_setup_line()}\n{header_only}"

    with patch("asyncio.sleep", return_value=None), pytest.raises(CoverageCollectionError):
        await pod_provider.preflight("ns", "svc")

    assert pod_provider._exec_in_pod.call_count == PREFLIGHT_ATTEMPTS


def test_split_setup_marker_tolerates_a_missing_marker(jacoco_provider):
    setup, body = jacoco_provider._split_setup_marker(CSV_REPORT)

    assert setup == "setup unknown"
    assert body == CSV_REPORT


async def test_collect_survives_container_noise_on_the_exec_stream(pod_provider):
    # The exec API merges stdout and stderr, so a shell warning can land ahead of the marker.
    # Reading it as the CSV header would make every real row malformed and zero the sample.
    pod_provider._exec_in_pod.return_value = (
        f"sh: warning: setlocale: LC_ALL: cannot change locale\n{_setup_line()}\n{CSV_REPORT}"
    )

    sample = await pod_provider.collect("ns", "svc", timestamp=1000)

    assert sample is not None
    assert sample.covered_lines == 12


async def test_preflight_retries_a_transient_kubernetes_error(pod_provider):
    # Not every warm-up failure is a CoverageCollectionError; a pod still settling can raise
    # anything, and it deserves the same retry rather than failing the run on the first try.
    pod_provider._exec_in_pod.side_effect = [
        RuntimeError("pod not found"),
        f"{_setup_line()}\n{CSV_REPORT}",
    ]

    with patch("asyncio.sleep", return_value=None):
        setup = await pod_provider.preflight("ns", "svc")

    assert setup == f"cli={DEFAULT_CLI_JAR} classfiles={DEFAULT_CLASSFILES_DIR}"
    assert pod_provider._exec_in_pod.call_count == 2
