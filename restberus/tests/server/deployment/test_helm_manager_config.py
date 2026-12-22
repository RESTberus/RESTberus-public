import pytest

from restberus.server.deployment.helm_manager import HelmManager
from restberus.server.errors import ExperimentNotFoundError
from tests._fixtures.settings import default_settings


@pytest.fixture
def helm_manager(tmp_path):
    return HelmManager(default_settings(helm_base_path=tmp_path))


def test_get_deployment_config_missing_raises_not_found(helm_manager):
    with pytest.raises(ExperimentNotFoundError) as exc_info:
        helm_manager.get_deployment_config("unknown_system", "unknown_chart")

    exc = exc_info.value
    assert isinstance(exc, ExperimentNotFoundError)
    assert exc.status_code == 404
    assert exc.details["system_name"] == "unknown_system"
    assert exc.details["chart_name"] == "unknown_chart"


def test_get_deployment_config_missing_not_bare_file_not_found(helm_manager):
    with pytest.raises(ExperimentNotFoundError) as exc_info:
        helm_manager.get_deployment_config("sys", "svc")

    # The bare FileNotFoundError must be translated, not leaked.
    assert not isinstance(exc_info.value, FileNotFoundError)


@pytest.mark.parametrize(
    "helm_values, expected_set",
    [
        (None, None),
        ({"image.tag": "v1"}, "image.tag=v1"),
    ],
    ids=["no-values", "with-values"],
)
def test_build_install_cmd(helm_manager, tmp_path, helm_values, expected_set):
    chart_path = tmp_path / "chart"
    cmd = helm_manager._build_install_cmd(
        release_name="my-release",
        chart_path=chart_path,
        namespace="my-ns",
        timeout=120,
        helm_values=helm_values,
    )

    assert cmd[0] == helm_manager.settings.helm_binary
    assert "upgrade" in cmd
    assert "--install" in cmd
    assert "--wait" in cmd
    assert "my-release" in cmd
    assert str(chart_path) in cmd
    assert "--namespace" in cmd
    assert "my-ns" in cmd
    assert "120s" in cmd

    if expected_set is None:
        assert "--set" not in cmd
    else:
        assert "--set" in cmd
        assert expected_set in cmd
