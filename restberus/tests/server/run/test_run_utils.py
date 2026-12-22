import logging

from restberus.server.deployment.k8s import ServiceEndpointInfo
from restberus.server.run.run_utils import resolve_target_url, select_endpoint


def _endpoint(service_name: str, port: int, url: str) -> ServiceEndpointInfo:
    return ServiceEndpointInfo(
        service_name=service_name,
        cluster_ip="10.0.0.1",
        port=port,
        url=url,
    )


def test_select_endpoint_no_match_returns_none():
    endpoints = [
        _endpoint("blog", 8080, "http://blog:8080"),
        _endpoint("api", 9092, "http://api:9092"),
    ]

    # Wrong port for "blog" and wrong service for 9092 -> nothing matches.
    assert select_endpoint(endpoints, "blog", 9092) is None
    assert select_endpoint(endpoints, "missing", 8080) is None
    assert select_endpoint([], "blog", 8080) is None


def test_select_endpoint_single_match_returns_it():
    target = _endpoint("blog", 8080, "http://blog:8080")
    endpoints = [
        _endpoint("blog", 9092, "http://blog:9092"),
        target,
        _endpoint("api", 8080, "http://api:8080"),
    ]

    result = select_endpoint(endpoints, "blog", 8080)

    assert result is target
    assert result.url == "http://blog:8080"


def test_select_endpoint_ambiguous_returns_first_and_warns(caplog):
    first = _endpoint("blog", 8080, "http://blog-a:8080")
    second = _endpoint("blog", 8080, "http://blog-b:8080")
    endpoints = [first, second, _endpoint("other", 8080, "http://other:8080")]

    with caplog.at_level(logging.WARNING):
        result = select_endpoint(endpoints, "blog", 8080)

    assert result is first
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert "Ambiguous endpoint discovery" in message
    # The warning reports the count and the url of the chosen (first) endpoint.
    assert "http://blog-a:8080" in message
    assert "blog:8080" in message


def test_resolve_target_url_miss_returns_none():
    endpoints = [_endpoint("blog", 8080, "http://blog:8080")]

    assert resolve_target_url(endpoints, "blog", 9092, "/api") is None
    assert resolve_target_url([], "blog", 8080, "/api") is None
