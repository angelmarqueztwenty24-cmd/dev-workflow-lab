"""Runtime settings, read from LAB_* environment variables."""

from pydantic_settings import BaseSettings, SettingsConfigDict

# Matches infra/docker/compose.yaml. Dev-only credentials.
DEFAULT_DATABASE_URL = "postgresql://app_user:app_user@127.0.0.1:55432/labdb"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LAB_", extra="ignore")

    # The API connects as app_user, a role that is subject to row-level security.
    database_url: str = DEFAULT_DATABASE_URL
    pool_max_size: int = 5
