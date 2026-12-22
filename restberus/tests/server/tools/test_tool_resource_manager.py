from unittest.mock import AsyncMock

import pytest

from restberus.server.tools.tool_resource_manager import ToolResourceManager
from tests._fixtures.settings import default_settings


def _make_rm(**settings_overrides):
    settings = default_settings(**settings_overrides)
    return ToolResourceManager(settings, AsyncMock(), AsyncMock())


@pytest.mark.parametrize(
    ("method", "data_key"),
    [
        ("create_oas_config_map", "spec.json"),
        ("create_wrapper_config_map", "run.sh"),
        ("create_dictionary_config_map", "dictionary.json"),
    ],
)
async def test_create_config_map_sets_data_key_and_label(method, data_key):
    rm = _make_rm()

    await getattr(rm, method)("cm-name", "ns", "content")

    rm._core.create_namespaced_config_map.assert_awaited_once()
    body = rm._core.create_namespaced_config_map.call_args.kwargs["body"]
    assert body.data == {data_key: "content"}
    assert body.metadata.labels == {"app.kubernetes.io/managed-by": "restberus"}
    assert body.metadata.name == "cm-name"
