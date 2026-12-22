import os
import tempfile
from typing import AsyncGenerator

import pytest
import pytest_asyncio

from restberus.server.config import Settings
from restberus.server.persistence.database import DatabaseManager
from restberus.server.persistence.experiment_run_repository import ExperimentRunRepository
from restberus.server.persistence.report_repository import ReportRepository
from restberus.server.persistence.telemetry_repository import TelemetryRepository


@pytest_asyncio.fixture
async def db_manager() -> AsyncGenerator[DatabaseManager, None]:
    with tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False) as f:
        tmp_path = f.name
    settings = Settings(database_url=f"sqlite:///{tmp_path}")
    db = DatabaseManager(settings)
    await db.initialize()
    yield db
    await db.close()
    os.unlink(tmp_path)


@pytest.fixture
def experiment_repo(db_manager: DatabaseManager) -> ExperimentRunRepository:
    return ExperimentRunRepository(db_manager)


@pytest.fixture
def telemetry_repo(db_manager: DatabaseManager) -> TelemetryRepository:
    return TelemetryRepository(db_manager)


@pytest.fixture
def report_repo(db_manager: DatabaseManager) -> ReportRepository:
    return ReportRepository(db_manager)
