import pytest

from restberus.server.telemetry.faults import FaultAnalyzer
from restberus.server.telemetry.faults.model import FaultOrigin, FaultSignature
from restberus.server.telemetry.faults.store import FaultStore
from tests.server.telemetry.faults._helpers import _entry, _span


@pytest.fixture
def analyzer():
    return FaultAnalyzer(service_name="test-service")


def test_visible_500_propagated_from_downstream_is_downstream(analyzer):
    """Target returns 500 but the deepest 5XX span is a downstream service."""
    spans = [
        _span("test-service", "/op-root", start=10, status=500),
        _span("svc-downstream", "/op-child", start=20, status=500, parent="p1"),
    ]
    analyzer.add_entry(_entry(500, "Error"), spans)

    assert analyzer.get_unique_faults_5xx() == 1
    assert analyzer.get_downstream_unique_faults_5xx() == 1


def test_visible_500_self_origin_not_downstream(analyzer):
    """Target returns 500 and the only 5XX span is the target itself -> not downstream."""
    spans = [
        _span("test-service", "/op-root", start=10, status=500),
    ]
    analyzer.add_entry(_entry(500, "Error"), spans)

    assert analyzer.get_unique_faults_5xx() == 1
    assert analyzer.get_downstream_unique_faults_5xx() == 0


def test_visible_500_without_trace_is_not_downstream(analyzer):
    """No trace evidence -> attributed to the target service, not downstream."""
    analyzer.add_entry(_entry(500, "Error"), None)

    assert analyzer.get_unique_faults_5xx() == 1
    assert analyzer.get_downstream_unique_faults_5xx() == 0


def test_hidden_fault_in_downstream_service_is_downstream(analyzer):
    """Entry 200 with a downstream span 500 -> hidden downstream fault."""
    spans = [
        _span("test-service", "/op-root", start=10, status=200),
        _span("svc-downstream", "/op-child", start=20, status=500, parent="p1"),
    ]
    analyzer.add_entry(_entry(200, "OK"), spans)

    assert analyzer.get_unique_faults_5xx() == 1
    assert analyzer.get_downstream_unique_faults_5xx() == 1


def test_hidden_fault_in_target_service_not_downstream(analyzer):
    """A hidden 500 whose failing span is the target service is not counted as downstream."""
    spans = [
        _span("svc-root", "/op-root", start=10, status=200),
        _span("test-service", "/op-child", start=20, status=500, parent="p1"),
    ]
    analyzer.add_entry(_entry(200, "OK"), spans)

    assert analyzer.get_unique_faults_5xx() == 1
    assert analyzer.get_downstream_unique_faults_5xx() == 0


def test_downstream_fault_deduplicated(analyzer):
    """Repeated downstream 500 with the same trace path and body stays a single fault."""
    spans1 = [
        _span("test-service", "/op-root", start=10, status=500),
        _span("svc-downstream", "/op-child", start=20, status=500, parent="p1"),
    ]
    spans2 = [
        _span("test-service", "/op-root", start=30, status=500),
        _span("svc-downstream", "/op-child", start=40, status=500, parent="p2"),
    ]
    analyzer.add_entry(_entry(500, "Error"), spans1)
    analyzer.add_entry(_entry(500, "Error"), spans2)

    assert analyzer.get_unique_faults_5xx() == 1
    assert analyzer.get_downstream_unique_faults_5xx() == 1


def _self_origin_spans(t):
    """A 500 trace whose only 5XX span is the target (downstream child returned 200)."""
    return [
        _span("test-service", "/op-root", start=t, status=500),
        _span("svc-downstream", "/op-child", start=t + 1, status=200, parent="p"),
    ]


def _downstream_origin_spans(t):
    """Same services+ops as _self_origin_spans (so the trace path matches), but the
    deepest 5XX is the downstream child -> downstream origin."""
    return [
        _span("test-service", "/op-root", start=t, status=500),
        _span("svc-downstream", "/op-child", start=t + 1, status=500, parent="p"),
    ]


def test_visible_downstream_flag_set_on_later_merge(analyzer):
    """A self-origin 500 and a downstream-origin 500 with disjoint trace paths are separate."""
    analyzer.add_entry(_entry(500, "Error"), _self_origin_spans(10))
    analyzer.add_entry(_entry(500, "Error"), _downstream_origin_spans(30))

    assert analyzer.get_unique_faults_5xx() == 2
    assert analyzer.get_downstream_unique_faults_5xx() == 1


def test_visible_downstream_flag_order_independent(analyzer):
    """Order does not change the bucket count for disjoint path origins."""
    analyzer.add_entry(_entry(500, "Error"), _downstream_origin_spans(10))
    analyzer.add_entry(_entry(500, "Error"), _self_origin_spans(30))

    assert analyzer.get_unique_faults_5xx() == 2
    assert analyzer.get_downstream_unique_faults_5xx() == 1


def test_hidden_detection_disabled_skips_downstream_fault():
    """With detect_hidden_faults=False, a 200 entry with a downstream 500 span is ignored."""
    analyzer = FaultAnalyzer(service_name="test-service", detect_hidden_faults=False)
    spans = [
        _span("test-service", "/op-root", start=10, status=200),
        _span("svc-downstream", "/op-child", start=20, status=500, parent="p1"),
    ]
    analyzer.add_entry(_entry(200, "OK"), spans)

    assert analyzer.get_unique_faults_5xx() == 0
    assert analyzer.get_downstream_unique_faults_5xx() == 0


def test_hidden_detection_disabled_keeps_visible_fault():
    """Disabling hidden detection does not affect client-visible 5XX faults."""
    analyzer = FaultAnalyzer(service_name="test-service", detect_hidden_faults=False)
    analyzer.add_entry(_entry(500, "Error"), None)

    assert analyzer.get_unique_faults_5xx() == 1


def test_target_unique_faults_5xx_counts_target_origin(analyzer):
    """A 500 attributed to the target service counts toward target unique 5XX faults."""
    analyzer.add_entry(_entry(500, "Error"), None)

    assert analyzer.get_target_unique_faults_5xx() == 1
    assert analyzer.get_downstream_unique_faults_5xx() == 0


def test_target_unique_faults_5xx_excludes_pure_downstream(analyzer):
    """A hidden fault originating only downstream is not a target fault."""
    spans = [
        _span("test-service", "/op-root", start=10, status=200),
        _span("svc-downstream", "/op-child", start=20, status=500, parent="p1"),
    ]
    analyzer.add_entry(_entry(200, "OK"), spans)

    assert analyzer.get_downstream_unique_faults_5xx() == 1
    assert analyzer.get_target_unique_faults_5xx() == 0


def _target_sig(operation, body):
    """A visible target-service 500 signature with a single-op trace path."""
    return FaultSignature(
        origin=FaultOrigin("test-service", operation, 500),
        trace_path=(("test-service", operation),),
        body_words=frozenset(body.split()),
    )


def test_target_faults_with_incompatible_paths_stay_separate():
    """Two target faults with incompatible trace paths stay separate."""
    store = FaultStore(threshold=0.7, target="test-service")
    store.add(_target_sig("/a", "internal server error"), 500)
    store.add(_target_sig("/b", "internal server error"), 500)

    assert store.unique_faults_5xx() == 2


def test_hidden_unique_faults_via_analyzer(analyzer):
    """Entry with 200 + downstream 500 span is counted as a hidden fault."""
    spans = [
        _span("test-service", "/op-root", start=10, status=200),
        _span("svc-downstream", "/op-child", start=20, status=500, parent="p1"),
    ]
    analyzer.add_entry(_entry(200, "OK"), spans)

    assert analyzer.get_hidden_unique_faults_5xx() == 1


def test_visible_fault_not_counted_as_hidden(analyzer):
    """A visible 500 is not counted as a hidden fault."""
    analyzer.add_entry(_entry(500, "Error"), None)

    assert analyzer.get_hidden_unique_faults_5xx() == 0


def test_visible_and_hidden_cross_merge(analyzer):
    """A visible 500 and a hidden 200 with the same downstream 500 origin merge."""
    spans_vis = [
        _span("test-service", "/op-root", start=10, status=500),
        _span("svc-downstream", "/op-child", start=20, status=500, parent="p1"),
    ]
    spans_hid = [
        _span("test-service", "/op-root", start=30, status=200),
        _span("svc-downstream", "/op-child", start=40, status=500, parent="p2"),
    ]

    analyzer.add_entry(_entry(500, "Error"), spans_vis)
    analyzer.add_entry(_entry(200, "OK"), spans_hid)

    assert analyzer.get_unique_faults_5xx() == 1
    assert analyzer.get_hidden_unique_faults_5xx() == 0
    assert analyzer.get_downstream_unique_faults_5xx() == 1


def test_visible_and_hidden_cross_merge_order_independent(analyzer):
    """Order independence: hidden observation added before visible observation."""
    spans_hid = [
        _span("test-service", "/op-root", start=10, status=200),
        _span("svc-downstream", "/op-child", start=20, status=500, parent="p1"),
    ]
    spans_vis = [
        _span("test-service", "/op-root", start=30, status=500),
        _span("svc-downstream", "/op-child", start=40, status=500, parent="p2"),
    ]

    analyzer.add_entry(_entry(200, "OK"), spans_hid)
    analyzer.add_entry(_entry(500, "Error"), spans_vis)

    assert analyzer.get_unique_faults_5xx() == 1
    assert analyzer.get_hidden_unique_faults_5xx() == 0
    assert analyzer.get_downstream_unique_faults_5xx() == 1


def test_visible_and_hidden_different_downstream_services_stay_separate(analyzer):
    """Visible and hidden faults in different downstream services stay separate."""
    spans_vis = [
        _span("test-service", "/op-root", start=10, status=500),
        _span("svc-downstream-a", "/op-child", start=20, status=500, parent="p1"),
    ]
    spans_hid = [
        _span("test-service", "/op-root", start=30, status=200),
        _span("svc-downstream-b", "/op-child", start=40, status=500, parent="p2"),
    ]

    analyzer.add_entry(_entry(500, "Error"), spans_vis)
    analyzer.add_entry(_entry(200, "OK"), spans_hid)

    assert analyzer.get_unique_faults_5xx() == 2
    assert analyzer.get_hidden_unique_faults_5xx() == 1
    assert analyzer.get_downstream_unique_faults_5xx() == 2
