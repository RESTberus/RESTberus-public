"""Direct tests for the FaultStore merge policy."""

from restberus.server.telemetry.faults.model import FaultOrigin, FaultSignature
from restberus.server.telemetry.faults.store import FaultStore, _paths_compatible

_TARGET = "svc"
_ORIGIN_A = FaultOrigin("svc", None, 500)
_ORIGIN_B = FaultOrigin("downstream", None, 500)
_PATH = (("svc", "get /x"),)


class TestPathsCompatible:
    """Unit tests for the subset-based trace-path compatibility check."""

    def test_both_none(self):
        assert _paths_compatible(None, None) is True

    def test_one_none(self):
        assert _paths_compatible(None, _PATH) is True
        assert _paths_compatible(_PATH, None) is True

    def test_same_path(self):
        assert _paths_compatible(_PATH, _PATH) is True

    def test_proper_subset(self):
        full = (("svc", "get /x"), ("down", "get /y"))
        partial = (("svc", "get /x"),)
        assert _paths_compatible(partial, full) is True
        assert _paths_compatible(full, partial) is True

    def test_disjoint_sets(self):
        a = (("svc", "get /x"),)
        b = (("other", "get /y"),)
        assert _paths_compatible(a, b) is False

    def test_partial_overlap_no_subset(self):
        a = (("svc", "get /x"), ("db", "get /y"))
        b = (("svc", "get /x"), ("cache", "get /z"))
        assert _paths_compatible(a, b) is False


def test_hidden_and_visible_never_merge():
    """A hidden (body_words=None) and visible (body_words set) signature never merge."""
    store = FaultStore(threshold=0.7, target=_TARGET)
    visible = FaultSignature(_ORIGIN_A, _PATH, frozenset({"error"}))
    hidden = FaultSignature(_ORIGIN_A, _PATH, body_words=None)

    store.add(visible, 500)
    store.add(hidden, 500)
    assert store.unique_faults_5xx() == 2


def test_hidden_exact_gate_splits_on_status():
    """Hidden faults with different statuses are distinct buckets."""
    store = FaultStore(threshold=0.7, target=_TARGET)
    sig_500 = FaultSignature(FaultOrigin("downstream", "op", 500), _PATH, None)
    sig_502 = FaultSignature(FaultOrigin("downstream", "op", 502), _PATH, None)

    store.add(sig_500, 500)
    store.add(sig_502, 502)
    assert store.unique_faults_5xx() == 2


def test_hidden_exact_gate_merges_same_key():
    """Two hidden observations with identical signatures merge."""
    store = FaultStore(threshold=0.7, target=_TARGET)
    sig = FaultSignature(FaultOrigin("downstream", "op", 500), _PATH, None)

    store.add(sig, 500)
    store.add(sig, 500)
    assert store.unique_faults_5xx() == 1
    assert store.buckets[0].count == 2


def test_visible_tie_keeps_first_bucket():
    """When two buckets have equal Jaccard, the first (by insertion order) wins."""
    store = FaultStore(threshold=0.0, target=_TARGET)
    words = frozenset({"a", "b"})

    store.add(FaultSignature(_ORIGIN_A, None, words), 500)
    store.add(FaultSignature(_ORIGIN_B, None, words), 500)

    # Both have Jaccard 1.0; second observation merges into the first bucket
    assert store.unique_faults_5xx() == 1
    assert store.buckets[0].count == 2


def test_downstream_derived_from_mixed_origins():
    """A bucket with at least one non-target origin counts as downstream."""
    store = FaultStore(threshold=0.7, target=_TARGET)
    words = frozenset({"error"})

    store.add(FaultSignature(_ORIGIN_A, None, words), 500)
    assert store.downstream_unique_faults_5xx() == 0

    store.add(FaultSignature(_ORIGIN_B, None, words), 500)
    assert store.downstream_unique_faults_5xx() == 1


def test_hidden_unique_faults_5xx_counts_only_hidden():
    """hidden_unique_faults_5xx returns only buckets with body_words=None."""
    store = FaultStore(threshold=0.7, target=_TARGET)
    visible = FaultSignature(_ORIGIN_A, _PATH, frozenset({"error"}))
    hidden = FaultSignature(_ORIGIN_B, _PATH, body_words=None)

    store.add(visible, 500)
    store.add(hidden, 500)
    assert store.hidden_unique_faults_5xx() == 1


def test_hidden_unique_faults_empty_store():
    """An empty store has no hidden faults."""
    store = FaultStore(threshold=0.7, target=_TARGET)
    assert store.hidden_unique_faults_5xx() == 0


def test_hidden_and_visible_merge_on_same_traced_origin():
    """When both observations carry a genuine traced 5XX origin in the same service, they merge."""
    store = FaultStore(threshold=0.7, target=_TARGET)
    visible = FaultSignature(_ORIGIN_B, _PATH, frozenset({"error"}), traced=True)
    hidden = FaultSignature(_ORIGIN_B, _PATH, body_words=None, traced=True)

    store.add(visible, 500)
    store.add(hidden, 500)

    assert store.unique_faults_5xx() == 1
    assert store.hidden_unique_faults_5xx() == 0


def test_hidden_same_traced_origin_merges():
    """Two hidden faults sharing a traced 5XX origin service merge even if paths differ."""
    store = FaultStore(threshold=0.7, target=_TARGET)
    path_a = (("downstream", "get /a"),)
    path_b = (("downstream", "get /b"),)
    sig1 = FaultSignature(FaultOrigin("downstream", "op1", 500), path_a, None, traced=True)
    sig2 = FaultSignature(FaultOrigin("downstream", "op2", 500), path_b, None, traced=True)

    store.add(sig1, 500)
    store.add(sig2, 500)

    assert store.unique_faults_5xx() == 1


def test_hidden_different_traced_origin_stays_separate():
    """Hidden faults in different downstream services stay separate."""
    store = FaultStore(threshold=0.7, target=_TARGET)
    sig1 = FaultSignature(FaultOrigin("downstream1", "op", 500), _PATH, None, traced=True)
    sig2 = FaultSignature(FaultOrigin("downstream2", "op", 500), _PATH, None, traced=True)

    store.add(sig1, 500)
    store.add(sig2, 500)

    assert store.unique_faults_5xx() == 2
