"""Unit tests for token validation. No database, no network, no identity provider."""

from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from labapi.oidc import InvalidToken, verify_token
from labapi.testing import TEST_AUDIENCE, TEST_ISSUER, USERS, mint_token


def check(token: str, public_key: Any) -> object:
    return verify_token(
        token, key_resolver=lambda _t: public_key, issuer=TEST_ISSUER, audience=TEST_AUDIENCE
    )


def test_a_valid_token_yields_the_user_id(signing_key: rsa.RSAPrivateKey) -> None:
    token = mint_token(signing_key)
    assert check(token, signing_key.public_key()) == USERS["alice"]


def test_an_expired_token_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    with pytest.raises(InvalidToken):
        check(mint_token(signing_key, expires_in=-10), signing_key.public_key())


def test_the_wrong_issuer_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    with pytest.raises(InvalidToken):
        check(
            mint_token(signing_key, issuer="http://evil.test/realms/lab"), signing_key.public_key()
        )


def test_the_wrong_audience_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    with pytest.raises(InvalidToken):
        check(mint_token(signing_key, audience="some-other-api"), signing_key.public_key())


def test_a_token_signed_by_another_key_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(InvalidToken):
        check(mint_token(other), signing_key.public_key())


def test_an_unsigned_token_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    with pytest.raises(InvalidToken):
        check(mint_token(None, algorithm="none"), signing_key.public_key())


def test_a_token_using_a_shared_secret_algorithm_is_rejected(
    signing_key: rsa.RSAPrivateKey,
) -> None:
    with pytest.raises(InvalidToken):
        check(mint_token("x" * 64, algorithm="HS256"), signing_key.public_key())


def test_a_token_without_an_expiry_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    with pytest.raises(InvalidToken):
        check(mint_token(signing_key, omit=("exp",)), signing_key.public_key())


def test_a_token_without_a_subject_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    with pytest.raises(InvalidToken):
        check(mint_token(signing_key, omit=("sub",)), signing_key.public_key())


def test_a_subject_that_is_not_a_uuid_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    with pytest.raises(InvalidToken):
        check(mint_token(signing_key, sub="alice"), signing_key.public_key())


def test_garbage_is_rejected(signing_key: rsa.RSAPrivateKey) -> None:
    with pytest.raises(InvalidToken):
        check("not.a.jwt", signing_key.public_key())
