class RestberusError(Exception):
    """Base exception for all restberus errors."""

    status_code: int = 500
    retryable: bool = False

    def __init__(self, message: str, details: dict | None = None) -> None:
        """Initialize the custom exception.

        Args:
            message: The error message.
            details: Optional dictionary detailing the error context.
        """
        super().__init__(message)
        self.message = message
        self.details = details or {}


class HelmError(RestberusError):
    """Raised when a Helm command fails."""

    status_code: int = 502


class DeploymentError(RestberusError):
    """Raised when a deployment operation fails."""

    status_code: int = 502


class DeploymentTimeoutError(RestberusError, TimeoutError):
    """Raised when a deployment times out waiting for pods to be ready."""

    status_code: int = 504
    retryable: bool = True


class ToolRunError(RestberusError):
    """Raised when a tool Kubernetes Job fails or times out."""

    status_code: int = 500

    def __init__(
        self,
        message: str,
        details: dict | None = None,
        logs: dict[str, str] | None = None,
    ) -> None:
        if logs:
            details = {**(details or {}), "logs": logs}
        super().__init__(message, details)


class ToolCrashError(ToolRunError):
    """Raised when a tool Kubernetes Job crashes repeatedly."""

    status_code: int = 500
    retryable: bool = False


class ToolTimeoutError(ToolRunError, TimeoutError):
    """Raised when a tool Kubernetes Job times out."""

    status_code: int = 504
    retryable: bool = True


class ApiSpecError(RestberusError):
    """Raised when an OpenAPI specification cannot be resolved or parsed."""

    status_code: int = 400


class ExperimentNotFoundError(RestberusError):
    """Raised when an experiment is not found."""

    status_code: int = 404


class ExperimentReportError(RestberusError):
    """Raised when generating an experiment report fails."""

    status_code: int = 500


class RunError(RestberusError):
    """Raised when a run fails."""

    status_code: int = 500
