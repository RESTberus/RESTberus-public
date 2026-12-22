import re
from typing import Any, NamedTuple, Self

__all__ = ["OperationMatcher"]

_HTTP_METHODS = (
    "get",
    "post",
    "put",
    "delete",
    "patch",
    "head",
    "options",
    "trace",
    "connect",
)


class Operation(NamedTuple):
    method: str
    pattern: re.Pattern[str]
    template: str


class OperationMatcher:
    """Match concrete requests to the operations of an OpenAPI spec."""

    def __init__(self, openapi_spec: dict[str, Any] | None) -> None:
        """Build a matcher from a parsed OpenAPI specification.

        Args:
            openapi_spec: Parsed OpenAPI JSON.
        """
        self._operations = self._parse_operations(openapi_spec or {})
        self._cache: dict[tuple[str, str], str | None] = {}
        self._lenient_ops: list[tuple[str, re.Pattern[str], str]] | None = None
        self._lenient_cache: dict[tuple[str, str], frozenset[str]] = {}

    @classmethod
    def from_spec(cls, spec: dict[str, Any] | None) -> Self:
        """Build one matcher from an OpenAPI spec.

        Args:
            spec: Parsed OpenAPI spec. ``None`` entries are ignored.

        Returns:
            An :class:`OperationMatcher` over the union of the specs' paths.
        """
        merged: dict[str, Any] = {}
        if spec:
            merged.update(spec.get("paths") or {})
        return cls({"paths": merged})

    @property
    def operations(self) -> list[Operation]:
        """The parsed operations, in spec order."""
        return self._operations

    @property
    def operation_count(self) -> int:
        """Number of operations parsed from the spec."""
        return len(self._operations)

    def _parse_operations(self, spec: dict[str, Any]) -> list[Operation]:
        """Flatten the spec into one operation per (path, method).

        Args:
            spec: Parsed OpenAPI spec.

        Returns:
            The operations.
        """
        operations: list[Operation] = []
        paths = spec.get("paths", {})
        for path, methods in paths.items():
            if not isinstance(methods, dict):
                continue
            for method in _HTTP_METHODS:
                if method in methods:
                    operations.append(
                        Operation(
                            method=method.upper(),
                            pattern=self._path_to_regex(path),
                            template=path,
                        )
                    )
        return operations

    @staticmethod
    def _path_to_regex(path: str, param: str = "[^/]*") -> re.Pattern[str]:
        """Compile an OpenAPI path template to a regex.

        Args:
            path: OpenAPI path template, e.g. ``/users/{id}``.
            param: Regex fragment substituted for each ``{param}`` placeholder.

        Returns:
            A compiled regex pattern
        """
        regex = re.sub(r"\{[^}]+\}", param, path)
        if not regex.endswith("/"):
            regex += "/"
        regex += "?"
        return re.compile(regex)

    @staticmethod
    def _normalize_method(method: str) -> str:
        """Upper-case the method and fold HEAD into GET (as coverage does)."""
        normalized = method.upper()
        return "GET" if normalized == "HEAD" else normalized

    @staticmethod
    def _normalize_path(path: str) -> str:
        """Strip the query string and collapse any run of slashes to a single one."""
        path = path.split("?")[0]
        while "//" in path:
            path = path.replace("//", "/")
        return path

    @staticmethod
    def parse_operation_name(operation_name: str) -> tuple[str, str]:
        """Split a span operation name of the form ``"<METHOD> <path>"``.

        Returns ``("", operation_name)`` when there is no separating space.
        """
        method, sep, path = operation_name.partition(" ")
        if sep:
            return method, path
        return "", operation_name

    def match_index(self, method: str, path: str) -> int | None:
        """Index of the first operation matching ``(method, path)``.

        The method and path are normalized, then ``fullmatch``-ed against each
        same-method operation's regex; the first hit wins.

        Args:
            method: HTTP method of the request.
            path: request path.

        Returns:
            Index of the matching operation, or None if nothing matches.
        """
        method = self._normalize_method(method)
        path = self._normalize_path(path)
        for i, op in enumerate(self._operations):
            if method == op.method and op.pattern.fullmatch(path):
                return i
        return None

    def match_template(self, method: str, path: str) -> str | None:
        """Get the ``"<METHOD> <template>"`` string for the operation matching ``(method, path)``.

        Args:
            method: HTTP method of the request.
            path: request path.

        Returns:
            The method and path template of the matching operation, e.g. ``"GET /users/{id}"``.
        """
        key = (method, path)
        if key in self._cache:
            return self._cache[key]

        idx = self.match_index(method, path)
        result = None
        if idx is not None:
            op = self._operations[idx]
            result = f"{op.method} {op.template}"
        self._cache[key] = result
        return result

    def extract_path_params(self, method: str, path: str) -> tuple[str, dict[str, str]] | None:
        """Return ``(template, {param: value})`` for the operation matching ``(method, path)``.

        The first same-method operation whose template matches wins, mirroring
        ``match_index``. Only ``{placeholder}`` segments are captured; a matching
        operation with no placeholders yields an empty mapping. ``None`` is
        returned when no operation matches.

        Args:
            method: HTTP method of the request.
            path: request path.

        Returns:
            The path template and the concrete value of each path parameter, or
            ``None`` when nothing matches.
        """
        method = self._normalize_method(method)
        path = self._normalize_path(path)
        for op in self._operations:
            if method == op.method and op.pattern.fullmatch(path):
                params: dict[str, str] = {}
                for template_segment, concrete_segment in zip(
                    op.template.split("/"), path.split("/")
                ):
                    if template_segment[:1] == "{" and template_segment[-1:] == "}":
                        params[template_segment[1:-1]] = concrete_segment
                return op.template, params
        return None

    def match_templates_lenient(self, method: str, path: str) -> frozenset[str]:
        """Find all OAS templates that match the given method and path using lenient parameter matching.

        Unlike ``match_template``, which uses strict parameter matching, this method
        uses lenient matching that allows path parameters to contain slashes.

        Args:
            method: HTTP method of the request.
            path: request path.

        Returns:
            Frozenset of matching ``"<METHOD> <template>"`` strings. Empty if no match.
        """
        method = self._normalize_method(method)
        path = self._normalize_path(path)
        key = (method, path)
        if key in self._lenient_cache:
            return self._lenient_cache[key]

        if self._lenient_ops is None:
            self._lenient_ops = [
                (
                    op.method,
                    self._path_to_regex(op.template, param=".+"),
                    f"{op.method} {op.template}",
                )
                for op in self._operations
            ]
        hits = frozenset(
            tstr
            for m, pattern, tstr in self._lenient_ops
            if m == method and pattern.fullmatch(path)
        )
        self._lenient_cache[key] = hits
        return hits
