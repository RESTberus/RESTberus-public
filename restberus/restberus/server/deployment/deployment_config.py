from enum import StrEnum
from pathlib import Path
from typing import Self

from pydantic import BaseModel

__all__ = ["ApiConfig", "AuthConfig", "DeploymentConfig", "CoverageProviderName"]


class CoverageProviderName(StrEnum):
    """Supported code coverage provider names."""

    JACOCO = "jacoco"


class ApiConfig(BaseModel):
    """Configuration for the target API."""

    service_name: str
    port: int
    base_path: str
    readiness_path: str | None = None


class AuthConfig(BaseModel):
    """Auth-token injection via an in-pod mitmproxy sidecar."""

    script_path: str = "auth/auth.py"  # relative to chart dir; read by .Files.Get
    proxy_port: int = 9091
    image: str = "ghcr.io/restberus/mitmproxy:latest"
    type: str = "script"  # descriptive only


class JaccardConfig(BaseModel):
    """Configuration for Jaccard similarity calculations."""

    enabled: bool
    similarity: float


class DeploymentConfig(BaseModel):
    """Root model for parsing the deployment-config.json file."""

    api: ApiConfig
    auth: AuthConfig | None = None
    jaccard: JaccardConfig | None = None
    enable_tracing: bool = False

    @classmethod
    def from_config_file(cls, chart_path: Path) -> Self:
        """Parse deployment-config.json from a chart directory if it exists."""
        config_path = chart_path / "deployment-config.json"
        if not config_path.is_file():
            raise FileNotFoundError(f"No deployment-config.json found at {config_path}")
        return cls.model_validate_json(config_path.read_text())
