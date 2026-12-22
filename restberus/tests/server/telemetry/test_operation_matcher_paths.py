from restberus.server.telemetry.operation_matcher import OperationMatcher

_SPEC = {"paths": {"/users/{id}": {"get": {}}}}


def test_match_index_non_empty_segment_matches():
    matcher = OperationMatcher(_SPEC)
    assert matcher.match_index("GET", "/users/123") == 0


def test_match_index_empty_segment_matches():
    matcher = OperationMatcher(_SPEC)
    assert matcher.match_index("GET", "/users/") == 0


def test_normalize_path_collapses_triple_slashes():
    assert OperationMatcher._normalize_path("/a///b") == "/a/b"


def test_normalize_path_collapses_double_slashes():
    assert OperationMatcher._normalize_path("/a//b") == "/a/b"


def test_match_index_with_doubled_slashes_still_matches():
    matcher = OperationMatcher(_SPEC)
    assert matcher.match_index("GET", "/users//123") == 0


def test_match_index_with_tripled_slashes_still_matches():
    matcher = OperationMatcher(_SPEC)
    assert matcher.match_index("GET", "///users///123") == 0


def test_match_index_strips_query_string():
    matcher = OperationMatcher(_SPEC)
    assert matcher.match_index("GET", "/users/123?x=1") == 0


def test_match_template_strips_query_string():
    matcher = OperationMatcher(_SPEC)
    assert matcher.match_template("GET", "/users/123?x=1") == "GET /users/{id}"


def test_different_concrete_path_does_not_match():
    matcher = OperationMatcher(_SPEC)
    assert matcher.match_index("GET", "/orders/9") is None
    assert matcher.match_template("GET", "/orders/9") is None
