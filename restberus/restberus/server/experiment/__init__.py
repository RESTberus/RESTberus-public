"""Experiment package: domain models and (via submodules) orchestration managers."""

from .experiment import Experiment, ExperimentConfig

# NOTE: the managers (ExperimentManager and the ExperimentExecutor/ExperimentReporter halves) and
# the ExperimentContext are intentionally NOT re-exported here. They depend on the persistence
# repositories, which in turn import the domain models from this package; re-exporting them
# eagerly creates an import cycle whenever a persistence module is imported first. Import them
# directly from their submodules instead (e.g. `from .manager import ExperimentManager`).

__all__ = [
    "Experiment",
    "ExperimentConfig",
]
