"""Who is calling?

LAB ONLY. This trusts a plain X-User-Id header, which anyone can forge. It exists so the
database layer can be built and tested first. Lab 02 replaces it with a verified token from
an OIDC identity provider, and nothing below this module changes: the rest of the code only
ever sees a UUID. Never expose this API beyond localhost until that swap is done.
"""

from uuid import UUID

from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader

user_id_header = APIKeyHeader(
    name="X-User-Id",
    scheme_name="UserIdHeader",
    description="Lab-only identity. Replaced by an OIDC bearer token in Lab 02.",
    auto_error=False,
)


def current_user_id(raw: str | None = Security(user_id_header)) -> UUID:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing or invalid X-User-Id header",
    )
    if raw is None:
        raise unauthorized
    try:
        return UUID(raw)
    except ValueError:
        raise unauthorized from None
