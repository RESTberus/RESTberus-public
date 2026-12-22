import logging
from typing import Any

import jiter

logger = logging.getLogger(__name__)


def parse_k8s_api_response(response: Any) -> dict | None:
    """Parse a k8s api_client.call_api response to a dict.

    Args:
        response: The raw response from k8s API, which can be a string, bytes, or already a dict.

    Returns:
        The parsed dict, or ``None`` if the response type is unexpected.
    """
    if isinstance(response, str):
        return jiter.from_json(response.encode())
    if isinstance(response, bytes):
        return jiter.from_json(response)
    if isinstance(response, dict):
        return response
    logger.warning("Unexpected K8s API response type: %s", type(response).__name__)
    return None
