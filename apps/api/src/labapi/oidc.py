"""Verify an OIDC access token and return the user id it names.

Pure logic: no web framework, no database. The caller supplies a `key_resolver` that turns a
token into the public key that should have signed it. In production that is a JWKS client
(see `jwks_key_resolver`); in tests it is the test key. Keeping the two apart is what lets
every rule below be tested without an identity provider running.

Rules, each with a test:
- Only RS256 is accepted. The algorithm comes from this list, never from the token's own
  header, which closes the "alg: none" and "HS256 signed with the public key" attacks.
- Signature, issuer, audience and expiry are all checked. Skipping the audience check would
  accept tokens that were issued for some other API.
- `exp`, `iss`, `aud` and `sub` must be present. A token that never expires is refused.
- `sub` must be a UUID: in this lab it is the users.id the database knows.
"""

from collections.abc import Callable
from typing import Any
from uuid import UUID

import jwt
from jwt import PyJWKClient

KeyResolver = Callable[[str], Any]

ALLOWED_ALGORITHMS = ["RS256"]


class InvalidToken(Exception):
    """The token is not acceptable. The reason is kept for logs, never sent to the caller."""


def verify_token(token: str, *, key_resolver: KeyResolver, issuer: str, audience: str) -> UUID:
    try:
        key = key_resolver(token)
        claims = jwt.decode(
            token,
            key,
            algorithms=ALLOWED_ALGORITHMS,
            issuer=issuer,
            audience=audience,
            options={"require": ["exp", "iss", "aud", "sub"]},
        )
        return UUID(claims["sub"])
    except (jwt.PyJWTError, ValueError, TypeError) as exc:
        raise InvalidToken(str(exc)) from exc


def jwks_key_resolver(jwks_url: str) -> KeyResolver:
    """Fetch signing keys from the provider's JWKS endpoint, cached, refetched on a new key id.

    PyJWKClient already does the caching and the one refresh when a token names an unknown
    key (key rotation), so we use it instead of writing our own.
    """
    client = PyJWKClient(jwks_url, cache_keys=True, lifespan=300)

    def resolve(token: str) -> Any:
        return client.get_signing_key_from_jwt(token).key

    return resolve
