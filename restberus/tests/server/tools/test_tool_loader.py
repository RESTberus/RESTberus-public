import json

import pytest

from restberus.server.errors import ToolRunError
from restberus.server.tools.tool_loader import ToolLoader
from tests._fixtures.settings import default_settings


def _make_loader(tmp_path):
    return ToolLoader(default_settings(tool_executables_path=tmp_path))


async def test_load_success(tmp_path):
    tool_dir = tmp_path / "restler"
    tool_dir.mkdir()
    (tool_dir / "config.json").write_text(json.dumps({"image": "restler:latest"}), encoding="utf-8")
    (tool_dir / "wrapper.sh").write_text("#!/bin/sh\necho hi", encoding="utf-8")
    loader = _make_loader(tmp_path)

    tool = await loader.load("restler")

    assert tool.image == "restler:latest"
    assert tool.name == "restler"


async def test_load_env_defaults_to_empty(tmp_path):
    tool_dir = tmp_path / "restler"
    tool_dir.mkdir()
    (tool_dir / "config.json").write_text(json.dumps({"image": "restler:latest"}), encoding="utf-8")
    (tool_dir / "wrapper.sh").write_text("#!/bin/sh\necho hi", encoding="utf-8")
    loader = _make_loader(tmp_path)

    tool = await loader.load("restler")

    assert tool.env == {}


async def test_load_env_mapping(tmp_path):
    tool_dir = tmp_path / "autoresttest"
    tool_dir.mkdir()
    (tool_dir / "config.json").write_text(
        json.dumps(
            {
                "image": "autoresttest:latest",
                "env": {"LLM_ENGINE": "gpt-x", "LLM_API_BASE": "http://llm/v1"},
            }
        ),
        encoding="utf-8",
    )
    (tool_dir / "wrapper.sh").write_text("#!/bin/sh\necho hi", encoding="utf-8")
    loader = _make_loader(tmp_path)

    tool = await loader.load("autoresttest")

    assert tool.env == {"LLM_ENGINE": "gpt-x", "LLM_API_BASE": "http://llm/v1"}


async def test_load_env_not_an_object(tmp_path):
    tool_dir = tmp_path / "restler"
    tool_dir.mkdir()
    (tool_dir / "config.json").write_text(
        json.dumps({"image": "restler:latest", "env": ["LLM_ENGINE=gpt-x"]}), encoding="utf-8"
    )
    (tool_dir / "wrapper.sh").write_text("#!/bin/sh\necho hi", encoding="utf-8")
    loader = _make_loader(tmp_path)

    with pytest.raises(ToolRunError) as exc_info:
        await loader.load("restler")

    err = exc_info.value
    assert err.details["tool"] == "restler"
    assert "'env' must be an object" in err.message


async def test_load_env_non_string_value(tmp_path):
    tool_dir = tmp_path / "restler"
    tool_dir.mkdir()
    (tool_dir / "config.json").write_text(
        json.dumps({"image": "restler:latest", "env": {"WORKERS": 4}}), encoding="utf-8"
    )
    (tool_dir / "wrapper.sh").write_text("#!/bin/sh\necho hi", encoding="utf-8")
    loader = _make_loader(tmp_path)

    with pytest.raises(ToolRunError) as exc_info:
        await loader.load("restler")

    err = exc_info.value
    assert err.details["tool"] == "restler"
    assert "'WORKERS' must be a string" in err.message


async def test_load_missing_tool_dir(tmp_path):
    loader = _make_loader(tmp_path)

    with pytest.raises(ToolRunError) as exc_info:
        await loader.load("ghost")

    err = exc_info.value
    assert err.details["tool"] == "ghost"
    assert "Tool directory not found" in err.message


async def test_load_missing_config_json(tmp_path):
    (tmp_path / "restler").mkdir()
    loader = _make_loader(tmp_path)

    with pytest.raises(ToolRunError) as exc_info:
        await loader.load("restler")

    err = exc_info.value
    assert err.details["tool"] == "restler"
    assert "Tool config missing" in err.message


async def test_load_invalid_json_config(tmp_path):
    tool_dir = tmp_path / "restler"
    tool_dir.mkdir()
    (tool_dir / "config.json").write_text("{not valid json", encoding="utf-8")
    loader = _make_loader(tmp_path)

    with pytest.raises(ToolRunError) as exc_info:
        await loader.load("restler")

    err = exc_info.value
    assert err.details["tool"] == "restler"
    assert "Invalid tool config" in err.message


async def test_load_blank_image(tmp_path):
    tool_dir = tmp_path / "restler"
    tool_dir.mkdir()
    (tool_dir / "config.json").write_text(json.dumps({"image": "   "}), encoding="utf-8")
    loader = _make_loader(tmp_path)

    with pytest.raises(ToolRunError) as exc_info:
        await loader.load("restler")

    err = exc_info.value
    assert err.details["tool"] == "restler"
    assert "Image not specified" in err.message


async def test_load_missing_image_key(tmp_path):
    tool_dir = tmp_path / "restler"
    tool_dir.mkdir()
    (tool_dir / "config.json").write_text(json.dumps({"wrapper": "wrapper.sh"}), encoding="utf-8")
    loader = _make_loader(tmp_path)

    with pytest.raises(ToolRunError) as exc_info:
        await loader.load("restler")

    err = exc_info.value
    assert err.details["tool"] == "restler"
    assert "Image not specified" in err.message


async def test_load_missing_wrapper_file(tmp_path):
    tool_dir = tmp_path / "restler"
    tool_dir.mkdir()
    (tool_dir / "config.json").write_text(json.dumps({"image": "restler:latest"}), encoding="utf-8")
    # No wrapper.sh written on disk.
    loader = _make_loader(tmp_path)

    with pytest.raises(ToolRunError) as exc_info:
        await loader.load("restler")

    err = exc_info.value
    assert err.details["tool"] == "restler"
    assert "Tool wrapper missing" in err.message
