"""Fault deduplication for 5XX responses."""

from restberus.server.telemetry.faults.analyzer import FaultAnalyzer
from restberus.server.telemetry.faults.model import FaultDedupAlgorithm

__all__ = ["FaultAnalyzer", "FaultDedupAlgorithm"]
