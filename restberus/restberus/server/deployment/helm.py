from dataclasses import dataclass

__all__ = ["HelmResult"]


@dataclass(slots=True)
class HelmResult:
    """Captures the result of a Helm CLI invocation."""

    return_code: int
    stdout: str
    stderr: str
    command: str

    @property
    def success(self) -> bool:
        """Return True if the command exited with 0."""
        return self.return_code == 0
