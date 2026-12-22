from restberus.server.config import Settings


def default_settings(**overrides) -> Settings:
    """Return a `Settings` with in-memory SQLite, overridable per test."""
    return Settings(database_url="sqlite:///:memory:", **overrides)
