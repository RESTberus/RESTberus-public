import asyncio
import logging
from contextlib import asynccontextmanager
from typing import cast

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from hypercorn.asyncio import serve
from hypercorn.config import Config
from hypercorn.typing import Framework
from kubernetes_asyncio import client as k8s_client
from kubernetes_asyncio import config as k8s_config

from restberus.server.api.routers.experiments import router as experiments_router
from restberus.server.config import Settings
from restberus.server.deployment.helm_manager import HelmManager
from restberus.server.deployment.k8s_waiter import K8sWaiter
from restberus.server.errors import RestberusError
from restberus.server.experiment.context import ExperimentContext
from restberus.server.experiment.manager import ExperimentManager
from restberus.server.logging import setup_restberus_logging
from restberus.server.persistence.database import DatabaseManager
from restberus.server.persistence.experiment_run_repository import ExperimentRunRepository
from restberus.server.persistence.report_repository import ReportRepository
from restberus.server.persistence.telemetry_repository import TelemetryRepository
from restberus.server.registry import ServiceRegistry
from restberus.server.telemetry.code_coverage import (
    CodeCoverageCollector,
    JacocoProvider,
)
from restberus.server.telemetry.pod_log_collector import PodLogCollector
from restberus.server.telemetry.trace_collector import TraceCollector
from restberus.server.telemetry.traffic_log_collector import (
    TrafficLogCollector,
)
from restberus.server.tools import ToolManager
from restberus.server.tools.open_api_manager import OpenAPISpecificationManager

logger = logging.getLogger(__name__)
settings = Settings()


async def _init_k8s_clients(
    settings: Settings,
) -> tuple[k8s_client.CoreV1Api, k8s_client.BatchV1Api]:
    """Load kube config (from file or in-cluster) and build the core/batch API clients."""
    if settings.kubeconfig:
        await k8s_config.load_kube_config(persist_config=True, config_file=str(settings.kubeconfig))
    else:
        try:
            k8s_config.load_incluster_config()
        except k8s_config.ConfigException:
            await k8s_config.load_kube_config(persist_config=True)

    return k8s_client.CoreV1Api(), k8s_client.BatchV1Api()


async def _run_startup_reconciliation(
    app: FastAPI, experiment_run_repository: ExperimentRunRepository
) -> None:
    """Recover from a previous crash by cancelling orphaned experiments and sweeping namespaces.

    At boot the in-memory active map is empty, so anything still marked RUNNING in the DB was
    orphaned by a previous crash. Mark those terminal and sweep any leaked run namespaces.
    Best-effort: never block startup on reconciliation errors.
    """
    try:
        orphaned = await experiment_run_repository.mark_running_experiments_cancelled(
            "Orphaned by server restart"
        )
        if orphaned:
            logger.warning(
                "Marked %d orphaned RUNNING experiment(s) as cancelled: %s",
                len(orphaned),
                orphaned,
            )
        deleted_runs = await experiment_run_repository.delete_orphaned_runs()
        if deleted_runs:
            logger.warning(
                "Deleted %d orphaned non-terminal run(s): %s",
                len(deleted_runs),
                deleted_runs,
            )
        swept = await app.state.k8s_waiter.delete_namespaces_by_label(
            "app.kubernetes.io/managed-by=restberus"
        )
        if swept:
            logger.warning("Swept %d orphaned run namespace(s): %s", len(swept), swept)
    except Exception as exc:
        logger.warning("Startup reconciliation encountered an error: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage startup and shutdown lifecycle for the application."""
    # Startup
    settings = app.state.settings

    # Initialize Kubernetes client
    core_api, batch_api = await _init_k8s_clients(settings)

    # Initialize managers
    app.state.helm_manager = HelmManager(settings)
    app.state.k8s_waiter = K8sWaiter(settings, core_api)
    app.state.api_manager = OpenAPISpecificationManager(settings)

    coverage_collector = CodeCoverageCollector(settings, core_api)
    jacoco_provider = JacocoProvider(settings, core_api)
    coverage_collector.register_provider(jacoco_provider)
    app.state.code_coverage_collector = coverage_collector

    traffic_log_collector = TrafficLogCollector(settings, core_api)
    app.state.traffic_log_collector = traffic_log_collector

    trace_collector = TraceCollector(settings, core_api)
    app.state.trace_collector = trace_collector

    pod_log_collector = PodLogCollector(settings, core_api)
    app.state.pod_log_collector = pod_log_collector

    app.state.tool_manager = ToolManager(settings, core_api, batch_api)

    # Discover available tools and systems from disk for request validation.
    app.state.registry = ServiceRegistry.from_filesystem(settings)
    logger.info(
        "Discovered %d tools, %d systems",
        len(app.state.registry.tools),
        len(app.state.registry.systems),
    )

    # Initialize database
    db_manager = DatabaseManager(settings)
    await db_manager.initialize()
    app.state.db_manager = db_manager

    # Initialize repositories
    telemetry_repository = TelemetryRepository(db_manager)
    app.state.telemetry_repository = telemetry_repository

    experiment_run_repository = ExperimentRunRepository(db_manager)
    app.state.experiment_run_repository = experiment_run_repository

    report_repository = ReportRepository(db_manager)
    app.state.report_repository = report_repository

    # Initialize ExperimentManager
    experiment_context = ExperimentContext(
        settings=settings,
        helm_manager=app.state.helm_manager,
        k8s_waiter=app.state.k8s_waiter,
        tool_manager=app.state.tool_manager,
        api_manager=app.state.api_manager,
        code_coverage_collector=app.state.code_coverage_collector,
        traffic_log_collector=app.state.traffic_log_collector,
        trace_collector=app.state.trace_collector,
        pod_log_collector=app.state.pod_log_collector,
        telemetry_repo=telemetry_repository,
        experiment_run_repo=experiment_run_repository,
        report_repo=report_repository,
    )
    experiment_manager = ExperimentManager(experiment_context)
    app.state.experiment_manager = experiment_manager

    # Crash recovery: reconcile any state orphaned by a previous crash.
    await _run_startup_reconciliation(app, experiment_run_repository)

    logger.info("Application startup complete")

    yield

    # Shutdown
    logger.info("Shutting down")
    await experiment_manager.shutdown()
    await db_manager.close()

    # Clean up any namespaces
    try:
        swept = await app.state.k8s_waiter.delete_namespaces_by_label(
            "app.kubernetes.io/managed-by=restberus"
        )
        if swept:
            logger.warning("Swept %d run namespace(s) during shutdown: %s", len(swept), swept)
    except Exception as exc:
        logger.warning("Error sweeping namespaces during shutdown: %s", exc)

    # Close Kubernetes clients
    await core_api.api_client.close()  # type: ignore
    await batch_api.api_client.close()  # type: ignore

    logger.info("Application shutdown complete")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(
        title="Restberus Server",
        description="Orchestrator for integration test platform",
        version="0.1.0",
        lifespan=lifespan,
        openapi_url=None,
    )

    app.state.settings = settings
    app.include_router(experiments_router)

    @app.exception_handler(RestberusError)
    async def restberus_error_handler(request: Request, exc: RestberusError) -> JSONResponse:
        logger.error("Restberus error: %s (details: %s)", exc.message, exc.details)
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error_code": type(exc).__name__,
                "message": exc.message,
                "details": exc.details,
                "retryable": exc.retryable,
            },
        )

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        """Liveness probe: the process is up."""
        return {"status": "ok"}

    @app.get("/readyz")
    async def readyz() -> dict[str, str]:
        """Readiness probe: confirm the database connection is usable."""
        db: DatabaseManager = app.state.db_manager
        try:
            async with db.connection(create_new=True) as conn:
                await conn.execute("SELECT 1")
        except Exception as exc:
            logger.warning("Readiness check failed: %s", exc)
            raise HTTPException(status_code=503, detail="database not ready") from exc
        return {"status": "ready"}

    return app


app = create_app()


def main() -> None:
    """Entry point to run the FastAPI application using hypercorn."""
    setup_restberus_logging(
        log_level=app.state.settings.log_level,
        logs_directory=app.state.settings.logs_directory,
    )
    config = Config()
    config.bind = [f"{app.state.settings.listen_address}:{app.state.settings.listen_port}"]
    config.keep_alive_timeout = 30
    config.accesslog = None
    asyncio.run(serve(cast(Framework, app), config))


if __name__ == "__main__":
    main()
