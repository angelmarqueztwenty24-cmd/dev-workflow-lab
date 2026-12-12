"""Who is calling?

In "oidc" mode (the default) the caller proves who they are with a signed bearer token from
the identity provider, and the only thing the rest of the code ever sees is a UUID. In
"dev-header" mode a plain X-User-Id header is trusted, which anyone can forge: it exists for
tests and offline work only, is not part of the API contract, and logs a warning on startup.

Authentication (who are you) is the identity provider's job. Authorization (what may you
see) stays in Postgres row-level security. This module only answers the first question.
"""

import logging
from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from fastapi import HTTPException, Request, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import Settings
from .oidc import InvalidToken, KeyResolver, jwks_key_resolver, verify_token

logger = logging.getLogger("labapi.auth")

bearer_scheme = HTTPBearer(
    scheme_name="OidcBearer",
    description="Access token issued by the OIDC identity provider (Keycloak in the labs).",
    auto_error=False,
)

Authenticator = Callable[[HTTPAuthorizationCredentials | None, Request], UUID]


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def oidc_authenticator(*, key_resolver: KeyResolver, issuer: str, audience: str) -> Authenticator:
    def authenticate(credentials: HTTPAuthorizationCredentials | None, request: Request) -> UUID:
        if credentials is None:
            raise _unauthorized("Missing bearer token")
        try:
            return verify_token(
                credentials.credentials,
                key_resolver=key_resolver,
                issuer=issuer,
                audience=audience,
            )
        except InvalidToken as exc:
            # The reason goes to the log. The caller only learns that the token was refused.
            logger.warning("rejected token: %s", exc)
            raise _unauthorized("Invalid or expired token") from None

    return authenticate


def dev_header_authenticator() -> Authenticator:
    def authenticate(credentials: HTTPAuthorizationCredentials | None, request: Request) -> UUID:
        raw = request.headers.get("X-User-Id")
        try:
            if raw is None:
                raise ValueError
            return UUID(raw)
        except ValueError:
            raise _unauthorized("Missing or invalid X-User-Id header") from None

    return authenticate


def build_authenticator(
    settings: Settings, key_resolver: KeyResolver | None = None
) -> Authenticator:
    if settings.auth_mode == "dev-header":
        logger.warning("auth_mode=dev-header: identity is NOT verified. Never expose this.")
        return dev_header_authenticator()
    return oidc_authenticator(
        key_resolver=key_resolver or jwks_key_resolver(settings.jwks_url),
        issuer=settings.oidc_issuer,
        audience=settings.oidc_audience,
    )


def current_user_id(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Security(bearer_scheme)] = None,
) -> UUID:
    authenticator: Authenticator = request.app.state.authenticator
    return authenticator(credentials, request)
