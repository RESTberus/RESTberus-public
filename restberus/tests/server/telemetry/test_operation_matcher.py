import pytest

from restberus.server.telemetry.operation_matcher import OperationMatcher

_SPEC = {
    "paths": {
        "/api/v1/users": {"get": {}, "post": {}},
        "/api/v1/users/{id}": {"get": {}, "delete": {}},
    }
}

_PRICE_SPEC = {
    "paths": {
        "/api/v1/priceservice/prices": {"get": {}},
        "/api/v1/priceservice/prices/welcome": {"get": {}},
        "/api/v1/priceservice/prices/{routeId}/{trainType}": {"get": {}},
    }
}
_PRICE_TEMPLATE = "GET /api/v1/priceservice/prices/{routeId}/{trainType}"


def test_operation_count_and_operations():
    matcher = OperationMatcher(_SPEC)
    assert matcher.operation_count == 4
    assert len(matcher.operations) == 4


@pytest.mark.parametrize(
    "method,path,expected",
    [
        ("GET", "/api/v1/users", "GET /api/v1/users"),
        ("POST", "/api/v1/users", "POST /api/v1/users"),
        ("GET", "/api/v1/users/123", "GET /api/v1/users/{id}"),
        ("DELETE", "/api/v1/users/abc-def-99", "DELETE /api/v1/users/{id}"),
        ("HEAD", "/api/v1/users", "GET /api/v1/users"),  # HEAD folds to GET
        ("get", "/api/v1/users/1", "GET /api/v1/users/{id}"),  # method case-insensitive
        ("GET", "/api/v1/users/1?expand=true", "GET /api/v1/users/{id}"),  # query stripped
    ],
)
def test_match_template(method, path, expected):
    assert OperationMatcher(_SPEC).match_template(method, path) == expected


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/v1/users/123"),  # no POST on /{id}
        ("GET", "/api/v1/unknown"),  # path not in spec
        ("GET", "/api/v1/users/1/posts"),  # extra segment -> no fullmatch
    ],
)
def test_match_template_no_match(method, path):
    assert OperationMatcher(_SPEC).match_template(method, path) is None


def test_match_index_extra_segment_does_not_match():
    """[^/]* must not let an operation absorb an extra path segment."""
    matcher = OperationMatcher(_SPEC)
    assert matcher.match_index("GET", "/api/v1/users/1") == 2
    assert matcher.match_index("GET", "/api/v1/users/1/posts") is None


def test_empty_spec_matches_nothing():
    matcher = OperationMatcher(None)
    assert matcher.operation_count == 0
    assert matcher.match_template("GET", "/x") is None


def test_match_template_is_cached():
    matcher = OperationMatcher(_SPEC)
    first = matcher.match_template("GET", "/api/v1/users/1")
    second = matcher.match_template("GET", "/api/v1/users/1")
    assert first == second == "GET /api/v1/users/{id}"
    assert ("GET", "/api/v1/users/1") in matcher._cache


@pytest.mark.parametrize(
    "operation_name,expected",
    [
        ("GET /a/b", ("GET", "/a/b")),
        ("DELETE /a/b c", ("DELETE", "/a/b c")),
        ("noseparator", ("", "noseparator")),
    ],
)
def test_parse_operation_name(operation_name, expected):
    assert OperationMatcher.parse_operation_name(operation_name) == expected


def test_from_spec_builds_matcher_over_paths():
    spec = {"paths": {"/api/v1/orders/{id}": {"get": {}, "delete": {}}}}
    matcher = OperationMatcher.from_spec(spec)
    assert matcher.operation_count == 2
    assert matcher.match_template("GET", "/api/v1/orders/9") == "GET /api/v1/orders/{id}"
    assert matcher.match_template("DELETE", "/api/v1/orders/abc") == "DELETE /api/v1/orders/{id}"


def test_from_spec_handles_none_and_pathless():
    assert OperationMatcher.from_spec(None).operation_count == 0
    assert OperationMatcher.from_spec({}).operation_count == 0
    assert OperationMatcher.from_spec({"paths": {}}).operation_count == 0


# --- RESTgym [^/]* semantics: degenerate paths anchor to their endpoint --------


@pytest.mark.parametrize(
    "path",
    [
        "/api/v1/priceservice/prices/null/",  # empty trainType -> one trailing segment
        "/api/v1/priceservice/prices/XL/",  # arbitrary word, not id/uuid shaped
        "/api/v1/priceservice/prices/efda8424-f3b2-4940-bdfb-32e734a26fd0/",
        "/api/v1/priceservice/prices/http://wsawdln.info/",  # // collapses before matching
    ],
)
def test_degenerate_paths_anchor_to_endpoint(path):
    assert OperationMatcher(_PRICE_SPEC).match_template("GET", path) == _PRICE_TEMPLATE


def test_degenerate_and_strict_share_one_key():
    matcher = OperationMatcher(_PRICE_SPEC)
    degenerate = matcher.match_template("GET", "/api/v1/priceservice/prices/r1/")
    strict = matcher.match_template("GET", "/api/v1/priceservice/prices/r1/GaoTie")
    assert degenerate == strict == _PRICE_TEMPLATE


_ORDER_SPEC = {
    "paths": {
        "/api/v1/orderservice/order/{orderId}": {"get": {}},
        "/api/v1/orderservice/order/security/{checkDate}/{accountId}": {"get": {}},
    }
}


def test_lenient_recovers_unique_template_for_slash_value():
    """A slash-containing value that fails strict matching resolves to one template."""
    matcher = OperationMatcher(_PRICE_SPEC)
    path = "/api/v1/priceservice/prices/http://x.com/a/b/"  # // collapses; >2 trailing segs
    assert matcher.match_template("GET", path) is None  # strict cannot template it
    assert matcher.match_templates_lenient("GET", path) == frozenset({_PRICE_TEMPLATE})


def test_lenient_returns_all_candidates_when_ambiguous():
    """A catch-all and a deeper sibling both match leniently -> caller must not merge."""
    matcher = OperationMatcher(_ORDER_SPEC)
    path = "/api/v1/orderservice/order/security/a/b/c"
    assert matcher.match_template("GET", path) is None
    assert matcher.match_templates_lenient("GET", path) == frozenset(
        {
            "GET /api/v1/orderservice/order/{orderId}",
            "GET /api/v1/orderservice/order/security/{checkDate}/{accountId}",
        }
    )


def test_lenient_no_match_returns_empty():
    matcher = OperationMatcher(_PRICE_SPEC)
    assert matcher.match_templates_lenient("GET", "/api/v1/unknown/a/b") == frozenset()
    assert matcher.match_templates_lenient("POST", "/api/v1/priceservice/prices/a/b") == frozenset()


def test_lenient_normalizes_method_and_query():
    matcher = OperationMatcher(_PRICE_SPEC)
    # HEAD folds to GET; query string stripped; result still the unique price template.
    assert matcher.match_templates_lenient(
        "HEAD", "/api/v1/priceservice/prices/http:/x/a/b/?z=1"
    ) == frozenset({_PRICE_TEMPLATE})
