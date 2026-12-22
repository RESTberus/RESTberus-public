"""Body preprocessing and tokenization for fault deduplication."""

import json
import re
from collections.abc import Callable
from urllib.parse import unquote

import jiter

from restberus.server.telemetry.operation_matcher import OperationMatcher

DEFAULT_FAULT_FALLBACK_WORD = "500"


def _preprocess_languagetool(body: str) -> str:
    body = body.split("\n")[0]
    body = body.removeprefix("Error: Internal Error: ")
    body = body.replace("(''' (code 39))", "( (code 39))")
    body = re.sub(r"'[^']*'", " ", body)
    body = re.sub(r'"[^"]*"', " ", body)
    body = re.sub(r"[^a-zA-Z]+", " ", body)
    return body


def _preprocess_features_service(body: str) -> str:
    if "<body>" in body and "</body>" in body:
        body = body[body.find("<body>") : body.find("</body>")]
    return body


def _preprocess_json_message(body: str) -> str:
    try:
        message = jiter.from_json(body.encode()).get("message", "")
        if len(message.strip()) > 4:
            body = message
    except ValueError, AttributeError:
        pass
    return body


def _preprocess_market(body: str) -> str:
    try:
        message = jiter.from_json(body.encode())["message"]
        if isinstance(message, str):
            body = message
    except ValueError, KeyError, TypeError:
        pass
    return re.sub(r"\[.*\]", "", body)


def _preprocess_person_controller(body: str) -> str:
    for char in ('"', "'", ":", "{", "}", "[", "]", ","):
        body = body.replace(char, " ")
    return body


_BODY_PREPROCESSORS: dict[str, Callable[[str], str]] = {
    "languagetool": _preprocess_languagetool,
    "features-service": _preprocess_features_service,
    "market": _preprocess_market,
    "user-management": _preprocess_json_message,
    "newbee": _preprocess_json_message,
    "blog": _preprocess_json_message,
    "person-controller": _preprocess_person_controller,
}


_MESSAGE_KEYS: tuple[str, ...] = ("message", "error", "msg", "detail")

_TRANSIENT_KEYS: frozenset[str] = frozenset(
    {
        "timestamp",
        "time",
        "date",
        "requestId",
        "request_id",
        "traceId",
        "trace_id",
        "spanId",
        "span_id",
        "traceparent",
        "threadName",
        "thread",
        "trace",
    }
)

_ISO_TIMESTAMP_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?\b"
)
_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)


def strip_transient(value: object) -> object:
    """Recursively drop transient per-request fields from a parsed JSON value."""
    if isinstance(value, dict):
        return {k: strip_transient(v) for k, v in value.items() if k not in _TRANSIENT_KEYS}
    if isinstance(value, list):
        return [strip_transient(v) for v in value]
    return value


def descend_message(text: str) -> str:
    """Recover embedded JSON payloads inside message strings."""
    stripped = text.strip()
    if not stripped:
        return ""
    if stripped[0] in "{[":
        try:
            return normalize_json(json.loads(stripped))
        except ValueError, TypeError:
            return " ".join(stripped.split())
    match = re.search(r"[\[{]", stripped)
    if match is not None:
        try:
            payload = json.loads(stripped[match.start() :])
        except ValueError, TypeError:
            payload = None
        if payload is not None:
            prefix = stripped[: match.start()].strip()
            inner = normalize_json(payload)
            return f"{prefix} {inner}".strip() if prefix else inner
    return " ".join(stripped.split())


def normalize_json(value: object) -> str:
    """Flatten a parsed JSON value to comparable text."""
    if isinstance(value, dict):
        if "exception" in value:
            cleaned = strip_transient(value)
            return json.dumps(cleaned, sort_keys=True)
        for key in _MESSAGE_KEYS:
            val = value.get(key)
            if isinstance(val, str) and len(val.strip()) > 2:
                return descend_message(val)
        cleaned = strip_transient(value)
        return json.dumps(cleaned, sort_keys=True)
    if isinstance(value, list):
        return " ".join(part for part in (normalize_json(v) for v in value) if part)
    if isinstance(value, str):
        return descend_message(value)
    return str(value)


def normalize_json_error(body: str) -> str:
    """Normalize a JSON response body, removing transient fields."""
    if not body:
        return ""

    try:
        data = json.loads(body)
    except ValueError, TypeError:
        return body

    return normalize_json(data)


def _neutralize_request_inputs(
    body: str,
    request_path: str,
    templated_path: str,
    params: dict[str, str],
) -> str:
    """Replace per-request path values echoed in an error body with stable text.

    Fuzzed path-parameter values are echoed back by services in both the
    ``path`` field and the ``message`` of Spring error bodies. Leaving them in
    place fragments Jaccard comparison into one bucket per fuzzed value, so each
    concrete value is replaced with its OAS template segment (for the path) or
    blanked out (for message echoes).

    Args:
        body: Raw response body text.
        request_path: Concrete request path from the traffic entry.
        templated_path: OAS template for ``request_path``.
        params: Mapping of path-parameter name to its concrete value.

    Returns:
        The body with echoed request values neutralized.
    """
    if request_path != templated_path:
        body = body.replace(request_path, templated_path)

    values: set[str] = set()
    for value in params.values():
        if not value:
            continue
        values.add(value)
        decoded = unquote(value)
        if decoded != value:
            values.add(decoded)

    for value in sorted(values, key=len, reverse=True):
        if len(value) < 2:
            continue
        pattern = re.compile(
            rf"(?<![A-Za-z0-9_-]){re.escape(value)}(?![A-Za-z0-9_-])"
        )
        body = pattern.sub(" ", body)
    return body


def extract_words(
    service_name: str,
    response_body: str,
    *,
    request_method: str | None = None,
    request_path: str | None = None,
    operation_matcher: OperationMatcher | None = None,
) -> frozenset[str]:
    """Preprocess and tokenize a response body for Jaccard comparison.

    When a request context (method, path and the service's operation matcher) is
    supplied, fuzzed path-parameter values echoed back in the body are
    neutralized before normalization so they do not split one fault into many.

    Args:
        service_name: Identifier for service-specific preprocessing and thresholds.
        response_body: Raw response body text.
        request_method: HTTP method of the originating request.
        request_path: Concrete request path of the originating request.
        operation_matcher: Operation matcher for the target service.

    Returns:
        A set of normalized tokens.
    """
    if not response_body or not response_body.strip():
        return frozenset({DEFAULT_FAULT_FALLBACK_WORD})

    body = response_body
    if (
        request_method is not None
        and request_path is not None
        and operation_matcher is not None
    ):
        extracted = operation_matcher.extract_path_params(request_method, request_path)
        if extracted is not None:
            templated_path, params = extracted
            body = _neutralize_request_inputs(body, request_path, templated_path, params)

    preprocessor = _BODY_PREPROCESSORS.get(service_name)
    if preprocessor:
        body = preprocessor(body)
    else:
        body = normalize_json_error(body)

    normalized = _ISO_TIMESTAMP_RE.sub(" ", body)
    normalized = _UUID_RE.sub(" ", normalized)
    words = frozenset(normalized.split())
    return words if words else frozenset({DEFAULT_FAULT_FALLBACK_WORD})


def jaccard_similarity(set1: frozenset[str], set2: frozenset[str]) -> float:
    """Compute Jaccard similarity between two word sets."""
    if not set1 and not set2:
        return 1.0
    intersection = len(set1.intersection(set2))
    union = len(set1) + len(set2) - intersection
    return intersection / union if union > 0 else 0.0
