from unittest.mock import AsyncMock

import pytest
from httpx import ASGITransport, AsyncClient

from restberus.server.app import create_app
from restberus.server.registry import ServiceRegistry


@pytest.fixture
def app():
    app = create_app()
    # The router reaches into manager.executor / manager.reporter; point both back at the
    # same mock so tests can configure manager.<method> directly.
    manager = AsyncMock()
    manager.executor = manager
    manager.reporter = manager
    app.state.experiment_manager = manager
    app.state.registry = ServiceRegistry(
        tools=frozenset({"restler"}), systems=frozenset({"train-ticket"})
    )
    return app


@pytest.fixture
def client(app):
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture
def mock_manager(app):
    return app.state.experiment_manager
