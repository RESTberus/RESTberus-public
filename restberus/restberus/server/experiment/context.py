"""Shared dependency container for the experiment managers.

``ExperimentContext`` bundles the collaborators that the executor and the reporter both
need, so the application wires them once and hands the same context to each half (and to
the :class:`~restberus.server.experiment.manager.ExperimentManager` facade). It replaces the
old ``BaseExperimentManager`` base class: dependencies are now shared by composition rather
than inheritance.
"""

from dataclasses import dataclass

from restberus.server.config import Settings
from restberus.server.deployment.helm_manager import HelmManager
from restberus.server.deployment.k8s_waiter import K8sWaiter
from restberus.server.persistence.experiment_run_repository import ExperimentRunRepository
from restberus.server.persistence.report_repository import ReportRepository
from restberus.server.persistence.telemetry_repository import TelemetryRepository
from restberus.server.telemetry.code_coverage import CodeCoverageCollector
from restberus.server.telemetry.pod_log_collector import PodLogCollector
from restberus.server.telemetry.trace_collector import TraceCollector
from restberus.server.telemetry.traffic_log_collector import TrafficLogCollector
from restberus.server.tools.open_api_manager import OpenAPISpecificationManager
from restberus.server.tools.tool_manager import ToolManager

__all__ = [
    "ExperimentContext",
]


@dataclass(frozen=True, slots=True)
class ExperimentContext:
    """Shared dependencies for the experiment executor and reporter."""

    settings: Settings
    helm_manager: HelmManager
    k8s_waiter: K8sWaiter
    tool_manager: ToolManager
    api_manager: OpenAPISpecificationManager
    code_coverage_collector: CodeCoverageCollector
    traffic_log_collector: TrafficLogCollector
    trace_collector: TraceCollector
    pod_log_collector: PodLogCollector
    telemetry_repo: TelemetryRepository
    experiment_run_repo: ExperimentRunRepository
    report_repo: ReportRepository
