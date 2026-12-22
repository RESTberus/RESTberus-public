"""Unique fault counts for each pluggable deduplication algorithm."""

import pytest

from restberus.server.telemetry.faults import FaultAnalyzer, FaultDedupAlgorithm
from restberus.server.telemetry.faults.model import FaultCounts
from tests.server.telemetry.faults._helpers import _entry, _span

TARGET = "svc"

TRACED = [_span(TARGET, "/a", start=10, status=500)]
TRACED_DOWNSTREAM = [
    _span(TARGET, "/a", start=10, status=500),
    _span("db", "/q", start=20, status=500, parent="p"),
]
TRACED_DOWNSTREAM_X = [
    _span(TARGET, "/a", start=10, status=500),
    _span("x", "/q", start=20, status=500, parent="p"),
]
TRACED_DOWNSTREAM_Y = [
    _span(TARGET, "/a", start=10, status=500),
    _span("y", "/q", start=20, status=500, parent="p"),
]
HIDDEN = [
    _span(TARGET, "/b", start=10, status=200),
    _span("cache", "/k", start=20, status=500, parent="p"),
]

PAYLOAD_ONLY = FaultDedupAlgorithm.PAYLOAD_ONLY
OPERATION_ONLY = FaultDedupAlgorithm.OPERATION_ONLY
TRACE_PAYLOAD = FaultDedupAlgorithm.TRACE_PAYLOAD
TRACE_OPERATION = FaultDedupAlgorithm.TRACE_OPERATION
HYBRID = FaultDedupAlgorithm.HYBRID

SCENARIOS = {
    "untraced-same-operation-different-bodies": (
        [(_entry(500, "boom", path="/a"), None), (_entry(500, "other words", path="/a"), None)],
        {
            PAYLOAD_ONLY: FaultCounts(unique=2, target=2),
            OPERATION_ONLY: FaultCounts(unique=1, target=1),
            TRACE_PAYLOAD: FaultCounts(unique=2, target=2),
            TRACE_OPERATION: FaultCounts(unique=1, target=1),
            HYBRID: FaultCounts(unique=1, target=1),
        },
    ),
    "untraced-different-operations-same-body": (
        [(_entry(500, "boom", path="/a"), None), (_entry(500, "boom", path="/b"), None)],
        {
            PAYLOAD_ONLY: FaultCounts(unique=1, target=1),
            OPERATION_ONLY: FaultCounts(unique=2, target=2),
            TRACE_PAYLOAD: FaultCounts(unique=1, target=1),
            TRACE_OPERATION: FaultCounts(unique=2, target=2),
            HYBRID: FaultCounts(unique=2, target=2),
        },
    ),
    "traced-and-untraced-same-body": (
        [(_entry(500, "boom", path="/a"), None), (_entry(500, "boom", path="/a"), TRACED)],
        {
            PAYLOAD_ONLY: FaultCounts(unique=1, target=1),
            OPERATION_ONLY: FaultCounts(unique=1, target=1),
            TRACE_PAYLOAD: FaultCounts(unique=2, target=2),
            TRACE_OPERATION: FaultCounts(unique=2, target=2),
            HYBRID: FaultCounts(unique=2, target=2),
        },
    ),
    "untraced-does-not-chain-incompatible-traced": (
        [
            (_entry(500, "boom", path="/a"), None),
            (_entry(500, "boom", path="/a"), TRACED_DOWNSTREAM_X),
            (_entry(500, "boom", path="/a"), TRACED_DOWNSTREAM_Y),
        ],
        {
            PAYLOAD_ONLY: FaultCounts(unique=1, target=1),
            OPERATION_ONLY: FaultCounts(unique=1, target=1),
            TRACE_PAYLOAD: FaultCounts(unique=3, target=1, downstream=2),
            TRACE_OPERATION: FaultCounts(unique=3, target=1, downstream=2),
            HYBRID: FaultCounts(unique=3, target=1, downstream=2),
        },
    ),
    "traced-downstream-and-hidden": (
        [
            (_entry(500, "boom", path="/a"), TRACED_DOWNSTREAM),
            (_entry(200, "ok", path="/b"), HIDDEN),
        ],
        {
            PAYLOAD_ONLY: FaultCounts(unique=1, target=1),
            OPERATION_ONLY: FaultCounts(unique=1, target=1),
            TRACE_PAYLOAD: FaultCounts(unique=2, downstream=2, hidden=1),
            TRACE_OPERATION: FaultCounts(unique=2, downstream=2, hidden=1),
            HYBRID: FaultCounts(unique=2, downstream=2, hidden=1),
        },
    ),
    "target-origin-different-operations-same-body": (
        [
            (_entry(500, "boom", path="/a"), [_span(TARGET, "/a", start=10, status=500)]),
            (_entry(500, "boom", path="/b"), [_span(TARGET, "/b", start=10, status=500)]),
        ],
        {
            PAYLOAD_ONLY: FaultCounts(unique=1, target=1),
            OPERATION_ONLY: FaultCounts(unique=2, target=2),
            TRACE_PAYLOAD: FaultCounts(unique=2, target=2),
            TRACE_OPERATION: FaultCounts(unique=2, target=2),
            HYBRID: FaultCounts(unique=2, target=2),
        },
    ),
    "hidden-same-downstream-service-different-operations": (
        [
            (_entry(200, "ok", path="/b"), HIDDEN),
            (
                _entry(200, "ok", path="/c"),
                [
                    _span(TARGET, "/c", start=10, status=200),
                    _span("cache", "/m", start=20, status=500, parent="p"),
                ],
            ),
        ],
        {
            PAYLOAD_ONLY: FaultCounts(),
            OPERATION_ONLY: FaultCounts(),
            TRACE_PAYLOAD: FaultCounts(unique=1, downstream=1, hidden=1),
            TRACE_OPERATION: FaultCounts(unique=1, downstream=1, hidden=1),
            HYBRID: FaultCounts(unique=1, downstream=1, hidden=1),
        },
    ),
    "traced-same-operation-different-bodies": (
        [(_entry(500, "boom", path="/a"), TRACED), (_entry(500, "other words", path="/a"), TRACED)],
        {
            PAYLOAD_ONLY: FaultCounts(unique=2, target=2),
            OPERATION_ONLY: FaultCounts(unique=1, target=1),
            TRACE_PAYLOAD: FaultCounts(unique=2, target=2),
            TRACE_OPERATION: FaultCounts(unique=1, target=1),
            HYBRID: FaultCounts(unique=2, target=2),
        },
    ),
    "traced-same-downstream-origin-different-operations": (
        [
            (_entry(500, "boom", path="/a"), TRACED_DOWNSTREAM),
            (
                _entry(500, "boom", path="/b"),
                [
                    _span(TARGET, "/b", start=10, status=500),
                    _span("db", "/q", start=20, status=500, parent="p"),
                ],
            ),
        ],
        {
            PAYLOAD_ONLY: FaultCounts(unique=1, target=1),
            OPERATION_ONLY: FaultCounts(unique=2, target=2),
            TRACE_PAYLOAD: FaultCounts(unique=1, downstream=1),
            TRACE_OPERATION: FaultCounts(unique=2, downstream=2),
            HYBRID: FaultCounts(unique=1, downstream=1),
        },
    ),
}


class TestDedupAlgorithms:
    @pytest.mark.parametrize(
        ("faults", "algorithm", "expected"),
        [
            pytest.param(faults, algorithm, counts, id=f"{name}-{algorithm}")
            for name, (faults, expected) in SCENARIOS.items()
            for algorithm, counts in expected.items()
        ],
    )
    def test_unique_counts(self, faults, algorithm, expected):
        analyzer = FaultAnalyzer(TARGET, algorithm=algorithm)
        for entry, spans in faults:
            analyzer.add_entry(entry, spans)

        counts = FaultCounts(
            unique=analyzer.get_unique_faults_5xx(),
            target=analyzer.get_target_unique_faults_5xx(),
            downstream=analyzer.get_downstream_unique_faults_5xx(),
            hidden=analyzer.get_hidden_unique_faults_5xx(),
        )
        assert counts == expected
