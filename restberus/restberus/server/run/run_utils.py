import logging

from restberus.server.deployment.k8s import ServiceEndpointInfo

logger = logging.getLogger(__name__)

__all__ = [
    "select_endpoint",
    "resolve_target_url",
]


def select_endpoint(
    endpoints: list[ServiceEndpointInfo], service_name: str, port: int
) -> ServiceEndpointInfo | None:
    """Select the discovered endpoint for a service on a specific port.

    Returns:
        The best matching endpoint, or None if no match is found.
    """
    matches = [ep for ep in endpoints if ep.service_name == service_name and ep.port == port]
    if not matches:
        return None
    if len(matches) > 1:
        logger.warning(
            "Ambiguous endpoint discovery: %d endpoints match %s:%d; using the first (%s)",
            len(matches),
            service_name,
            port,
            matches[0].url,
        )
    return matches[0]


def resolve_target_url(
    endpoints: list[ServiceEndpointInfo], service_name: str, port: int, base_path: str
) -> str | None:
    """Pick the best in-cluster URL for a service from discovered endpoints."""
    match = select_endpoint(endpoints, service_name, port)
    if match is None:
        return None

    url = match.url.rstrip("/")
    base = base_path.strip()
    if base in ("", "/"):
        return url
    path = base if base.startswith("/") else f"/{base}"
    return f"{url}{path.rstrip('/')}"
