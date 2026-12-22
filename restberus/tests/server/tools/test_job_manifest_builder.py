from pathlib import Path

from restberus.server.tools.constants import HARD_DEADLINE_BUFFER_SECONDS
from restberus.server.tools.job_manifest_builder import build_job_manifest
from restberus.server.tools.models import ToolRunResourceNames
from restberus.server.tools.tool import Tool, ToolRunRequest, ToolRuntimeResources


def _make_tool(env: dict[str, str] | None = None) -> Tool:
    return Tool(
        name="restler",
        image="restler:latest",
        dir=Path("restler"),
        wrapper_path=Path("restler/wrapper.sh"),
        runtime_resources=ToolRuntimeResources(
            cpu_limit="2",
            cpu_request="1",
            memory_limit="2Gi",
            memory_request="1Gi",
        ),
        env=env or {},
    )


def test_build_dictionary_volume_present_and_absent():
    request = ToolRunRequest(
        tool="restler",
        target_url="http://svc",
        namespace="ns",
        oas_content="{}",
        dictionary_content="{}",
        interaction_budget=10,
        timeout_seconds=120,
        enable_tracing=False,
    )

    with_dict = build_job_manifest(
        request,
        _make_tool(),
        ToolRunResourceNames.for_job("job-x", has_dictionary=True),
        "ns",
    )
    pod_spec = with_dict.spec.template.spec
    container = pod_spec.containers[0]
    assert "dict-volume" in {v.name for v in pod_spec.volumes}
    assert "dict-volume" in {m.name for m in container.volume_mounts}

    without_dict = build_job_manifest(
        request,
        _make_tool(),
        ToolRunResourceNames.for_job("job-x", has_dictionary=False),
        "ns",
    )
    assert "dict-volume" not in {v.name for v in without_dict.spec.template.spec.volumes}


def _build_with_enforce(enforce_timeout: bool):
    request = ToolRunRequest(
        tool="restler",
        target_url="http://svc",
        namespace="ns",
        oas_content="{}",
        dictionary_content=None,
        interaction_budget=10,
        timeout_seconds=120,
        enable_tracing=False,
        enforce_timeout=enforce_timeout,
    )
    return build_job_manifest(
        request,
        _make_tool(),
        ToolRunResourceNames.for_job("job-x", has_dictionary=False),
        "ns",
    )


def test_active_deadline_set_when_timeout_enforced():
    job = _build_with_enforce(enforce_timeout=True)
    assert job.spec.active_deadline_seconds == 120 + HARD_DEADLINE_BUFFER_SECONDS
    env_names = {e.name for e in job.spec.template.spec.containers[0].env}
    assert {"TIME_BUDGET", "TIME_BUDGET_SECONDS"} <= env_names


def test_active_deadline_none_when_timeout_disabled():
    job = _build_with_enforce(enforce_timeout=False)
    assert job.spec.active_deadline_seconds is None
    # Tool wrappers still need the budget env vars even when the wall-clock cap is off.
    env_names = {e.name for e in job.spec.template.spec.containers[0].env}
    assert {"TIME_BUDGET", "TIME_BUDGET_SECONDS"} <= env_names


def _env_of(tool: Tool, **request_kwargs) -> dict[str, str]:
    request = ToolRunRequest(
        tool="restler",
        target_url="http://svc",
        namespace="ns",
        oas_content="{}",
        dictionary_content=None,
        interaction_budget=10,
        timeout_seconds=120,
        enable_tracing=False,
        **request_kwargs,
    )
    job = build_job_manifest(
        request,
        tool,
        ToolRunResourceNames.for_job("job-x", has_dictionary=False),
        "ns",
    )
    return {e.name: e.value for e in job.spec.template.spec.containers[0].env}


def test_tool_config_env_is_injected():
    env = _env_of(_make_tool({"LLM_ENGINE": "gpt-x", "LLM_API_BASE": "http://llm/v1"}))
    assert env["LLM_ENGINE"] == "gpt-x"
    assert env["LLM_API_BASE"] == "http://llm/v1"
    assert env["TARGET_URL"] == "http://svc"


def test_tool_config_env_cannot_override_managed_vars():
    env = _env_of(
        _make_tool({"TARGET_URL": "http://hijacked", "RANDOM_SEED": "1"}), execution_seed=7
    )
    assert env["TARGET_URL"] == "http://svc"
    assert env["RANDOM_SEED"] == "7"


def test_extra_env_overrides_tool_config_env():
    env = _env_of(
        _make_tool({"LLM_ENGINE": "default"}),
        extra_env={"LLM_ENGINE": "per-run", "API_KEY": "secret"},
    )
    assert env["LLM_ENGINE"] == "per-run"
    assert env["API_KEY"] == "secret"


def test_env_names_are_unique():
    tool = _make_tool({"LLM_ENGINE": "default", "TARGET_URL": "http://hijacked"})
    request = ToolRunRequest(
        tool="restler",
        target_url="http://svc",
        namespace="ns",
        oas_content="{}",
        dictionary_content=None,
        interaction_budget=10,
        timeout_seconds=120,
        enable_tracing=False,
        extra_env={"LLM_ENGINE": "per-run"},
    )
    job = build_job_manifest(
        request,
        tool,
        ToolRunResourceNames.for_job("job-x", has_dictionary=False),
        "ns",
    )
    env_vars = job.spec.template.spec.containers[0].env
    names = [e.name for e in env_vars]
    assert len(names) == len(set(names))
