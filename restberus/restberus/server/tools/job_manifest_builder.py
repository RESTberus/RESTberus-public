from kubernetes_asyncio import client as k8s_client

from restberus.server.tools.constants import (
    HARD_DEADLINE_BUFFER_SECONDS,
    LIFETIME_SECONDS,
    MANAGED_BY_LABEL,
)
from restberus.server.tools.models import ToolRunResourceNames
from restberus.server.tools.tool import Tool, ToolRunRequest

__all__ = ["build_job_manifest"]


def build_job_manifest(
    request: ToolRunRequest,
    tool: Tool,
    names: ToolRunResourceNames,
    namespace: str,
) -> k8s_client.V1Job:
    """Construct the Kubernetes Job manifest."""
    env = build_env(request, tool)
    volume_mounts = build_volume_mounts(names.dictionary_config_map)
    container = build_container_spec(request, tool, env, volume_mounts)
    volumes = build_volumes(names)

    tool_label = {
        "app.kubernetes.io/managed-by": MANAGED_BY_LABEL,
        "restberus/tool": str(tool.name),
    }
    return k8s_client.V1Job(
        api_version="batch/v1",
        kind="Job",
        metadata=k8s_client.V1ObjectMeta(
            name=names.job,
            namespace=namespace,
            labels=tool_label,
        ),
        spec=k8s_client.V1JobSpec(
            backoff_limit=request.job_backoff_limit,
            active_deadline_seconds=(
                request.timeout_seconds + HARD_DEADLINE_BUFFER_SECONDS
                if request.enforce_timeout and request.timeout_seconds
                else None
            ),
            ttl_seconds_after_finished=LIFETIME_SECONDS,
            template=k8s_client.V1PodTemplateSpec(
                metadata=k8s_client.V1ObjectMeta(
                    labels=tool_label,
                    annotations={
                        "sidecar.istio.io/inject": "false",
                    },
                ),
                spec=k8s_client.V1PodSpec(
                    restart_policy="Never",
                    containers=[container],
                    volumes=volumes,
                ),
            ),
        ),
    )


def build_env(request: ToolRunRequest, tool: Tool) -> list[k8s_client.V1EnvVar]:
    """Build the container environment.

    Later sources win: the tool's ``config.json`` provides defaults, the values restberus
    controls override them, and a run's ``extra_env`` overrides everything.
    """
    if request.timeout_seconds is None:
        time_budget_seconds = 3600 * 12  # Default to 12 hours if no timeout is set
    else:
        time_budget_seconds = request.timeout_seconds

    time_budget_minutes = time_budget_seconds // 60

    env: dict[str, str] = dict(tool.env)
    env.update(
        {
            "TARGET_URL": request.target_url,
            "TIME_BUDGET": str(time_budget_minutes),
            "TIME_BUDGET_SECONDS": str(time_budget_seconds),
            "INTERACTION_BUDGET": str(request.interaction_budget),
        }
    )

    if request.execution_seed is not None:
        env["RANDOM_SEED"] = str(request.execution_seed)

    env.update(request.extra_env)

    return [k8s_client.V1EnvVar(name=k, value=v) for k, v in env.items()]


def build_volume_mounts(dict_cm_name: str | None = None) -> list[k8s_client.V1VolumeMount]:
    volume_mounts = [
        k8s_client.V1VolumeMount(
            name="oas-volume",
            mount_path="/app/spec.json",
            sub_path="spec.json",
        ),
        k8s_client.V1VolumeMount(
            name="wrapper-volume",
            mount_path="/app/run.sh",
            sub_path="run.sh",
        ),
    ]
    if dict_cm_name:
        volume_mounts.append(
            k8s_client.V1VolumeMount(
                name="dict-volume",
                mount_path="/app/dictionary.json",
                sub_path="dictionary.json",
            )
        )
    return volume_mounts


def build_volumes(names: ToolRunResourceNames) -> list[k8s_client.V1Volume]:
    volumes = [
        k8s_client.V1Volume(
            name="oas-volume",
            config_map=k8s_client.V1ConfigMapVolumeSource(
                name=names.oas_config_map,
                default_mode=0o444,  # Read
            ),
        ),
        k8s_client.V1Volume(
            name="wrapper-volume",
            config_map=k8s_client.V1ConfigMapVolumeSource(
                name=names.wrapper_config_map,
                default_mode=0o555,  # Read and execute
            ),
        ),
    ]
    if names.dictionary_config_map:
        volumes.append(
            k8s_client.V1Volume(
                name="dict-volume",
                config_map=k8s_client.V1ConfigMapVolumeSource(
                    name=names.dictionary_config_map,
                    default_mode=0o444,  # Read
                ),
            )
        )
    return volumes


def build_container_spec(
    request: ToolRunRequest,
    tool: Tool,
    env: list[k8s_client.V1EnvVar],
    volume_mounts: list[k8s_client.V1VolumeMount],
) -> k8s_client.V1Container:
    resources = k8s_client.V1ResourceRequirements(
        limits={
            "cpu": tool.runtime_resources.cpu_limit,
            "memory": tool.runtime_resources.memory_limit,
        },
        requests={
            "cpu": tool.runtime_resources.cpu_request,
            "memory": tool.runtime_resources.memory_request,
        },
    )
    return k8s_client.V1Container(
        name="tool",
        image=tool.image,
        image_pull_policy=request.image_pull_policy,
        command=["/bin/sh", "/app/run.sh"],
        env=env,
        resources=resources,
        volume_mounts=volume_mounts,
    )
