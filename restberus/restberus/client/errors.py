"""Client-specific exceptions for the restberus client."""


class RestberusClientError(Exception):
    """Base exception for all restberus client errors."""

    def __init__(self, message: str, status_code: int | None = None, error_code: str | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code


class ServerError(RestberusClientError):
    """Raised when the server returns a 4xx or 5xx response."""


class ConnectionError(RestberusClientError):
    """Raised when a network failure occurs."""
