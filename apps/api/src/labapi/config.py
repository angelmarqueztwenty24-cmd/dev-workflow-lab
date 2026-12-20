"""Runtime settings, read from LAB_* environment variables."""

from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

# Matches infra/docker/compose.yaml. Dev-only credentials.
DEFAULT_DATABASE_URL = "postgresql://app_user:app_user@127.0.0.1:47102/labdb"

# Matches infra/keycloak/lab-realm.json and the idp service in compose.yaml. The host must be
# spelled exactly the same everywhere: a token's issuer is compared as a string, and
# "localhost" is not "127.0.0.1".
DEFAULT_OIDC_ISSUER = "http://127.0.0.1:47103/realms/lab"


# The loopback door into the local Kafka (infra/ports.env, infra/k8s/kind-config.yaml).
DEFAULT_KAFKA_BOOTSTRAP = "127.0.0.1:47181"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="LAB_", extra="ignore")

    kafka_bootstrap: str = DEFAULT_KAFKA_BOOTSTRAP

    # The API connects as app_user, a role that is subject to row-level security.
    database_url: str = DEFAULT_DATABASE_URL
    pool_max_size: int = 5

    # "oidc" verifies a signed bearer token. "dev-header" trusts a plain X-User-Id header and
    # exists only for tests and offline work. The safe mode is the default on purpose.
    auth_mode: Literal["oidc", "dev-header"] = "oidc"
    oidc_issuer: str = DEFAULT_OIDC_ISSUER
    oidc_audience: str = "lab-api"
    # Defaults to the Keycloak path under the issuer. Set it for other providers.
    oidc_jwks_url: str | None = None

    @property
    def jwks_url(self) -> str:
        return self.oidc_jwks_url or f"{self.oidc_issuer.rstrip('/')}/protocol/openid-connect/certs"
