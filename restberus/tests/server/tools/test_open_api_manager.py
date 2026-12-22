import json
from pathlib import Path

import pytest

from restberus.server.errors import ApiSpecError
from restberus.server.tools.open_api_manager import OpenAPISpecificationManager
from tests._fixtures.settings import default_settings


@pytest.fixture
def specs_dir(tmp_path: Path) -> Path:
    sys_dir = tmp_path / "train-ticket"
    sys_dir.mkdir()

    # JSON Spec
    spec_file = sys_dir / "svc.json"
    spec_file.write_text(
        json.dumps({"openapi": "3.0.0", "info": {"title": "Test API"}}), encoding="utf-8"
    )

    # YAML Spec
    yaml_file = sys_dir / "svc_yaml.yaml"
    yaml_file.write_text("openapi: 3.0.0\ninfo:\n  title: YAML API", encoding="utf-8")

    # Dictionary
    dict_file = sys_dir / "svc.dict.json"
    dict_file.write_text(json.dumps({"words": ["test", "data"]}), encoding="utf-8")

    # Invalid JSON
    invalid_json = sys_dir / "invalid.json"
    invalid_json.write_text("{invalid", encoding="utf-8")

    return tmp_path


@pytest.fixture
def oas_manager(specs_dir: Path) -> OpenAPISpecificationManager:
    return OpenAPISpecificationManager(default_settings(specs_path=specs_dir))


async def test_get_oas_json_success(oas_manager: OpenAPISpecificationManager):
    oas = await oas_manager.get_oas("train-ticket", "svc")
    assert oas["openapi"] == "3.0.0"
    assert oas["info"]["title"] == "Test API"


async def test_get_oas_yaml_success(oas_manager: OpenAPISpecificationManager):
    oas = await oas_manager.get_oas("train-ticket", "svc_yaml")
    assert oas["openapi"] == "3.0.0"
    assert oas["info"]["title"] == "YAML API"


async def test_get_oas_cache(oas_manager: OpenAPISpecificationManager):
    # First call
    oas1 = await oas_manager.get_oas("train-ticket", "svc")

    # Second call should come from cache
    assert ("train-ticket", "svc") in oas_manager._oas_cache

    oas2 = await oas_manager.get_oas("train-ticket", "svc")
    assert oas1 is oas2


async def test_get_oas_system_not_found(oas_manager: OpenAPISpecificationManager):
    with pytest.raises(ApiSpecError, match="System 'market' not found"):
        await oas_manager.get_oas("market", "svc")


async def test_get_oas_service_not_found(oas_manager: OpenAPISpecificationManager):
    with pytest.raises(ApiSpecError, match="OpenAPI spec not found for service 'unknown'"):
        await oas_manager.get_oas("train-ticket", "unknown")


async def test_get_oas_parse_error(oas_manager: OpenAPISpecificationManager):
    with pytest.raises(ApiSpecError, match="Failed to parse OpenAPI spec"):
        await oas_manager.get_oas("train-ticket", "invalid")


async def test_get_dictionary_success(oas_manager: OpenAPISpecificationManager):
    dictionary = await oas_manager.get_dictionary("train-ticket", "svc")
    assert dictionary is not None
    assert "words" in dictionary
    assert "test" in dictionary["words"]


async def test_get_dictionary_not_found(oas_manager: OpenAPISpecificationManager):
    # svc_yaml has no dictionary
    dictionary = await oas_manager.get_dictionary("train-ticket", "svc_yaml")
    assert dictionary is None


async def test_get_operation_matcher_is_cached(oas_manager: OpenAPISpecificationManager):
    matcher1 = await oas_manager.get_operation_matcher("train-ticket", "svc")
    assert ("train-ticket", "svc") in oas_manager._matcher_cache

    matcher2 = await oas_manager.get_operation_matcher("train-ticket", "svc")
    assert matcher1 is matcher2  # same compiled instance reused


async def test_get_service_matchers_keyed_by_stem_and_cached(
    oas_manager: OpenAPISpecificationManager,
):
    matchers = await oas_manager.get_service_matchers("train-ticket")
    # one matcher per loadable spec stem; invalid.json is skipped
    assert set(matchers) == {"svc", "svc_yaml"}
    # reuses the per-service matcher cache
    assert matchers["svc"] is await oas_manager.get_operation_matcher("train-ticket", "svc")
