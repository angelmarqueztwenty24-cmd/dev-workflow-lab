"""The API with real token authentication switched on (auth_mode = "oidc")."""

from collections.abc import Iterator

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from labapi.config import Settings
from labapi.main import create_app
from labapi.testing import TEST_AUDIENCE, TEST_ISSUER, USERS, mint_token

UNKNOWN_USER = "99999999-9999-4999-8999-999999999999"


@pytest.fixture
def oidc_client(
    app_conninfo: str, seeded: None, signing_key: rsa.RSAPrivateKey
) -> Iterator[TestClient]:
    settings = Settings(
        database_url=app_conninfo,
        auth_mode="oidc",
        oidc_issuer=TEST_ISSUER,
        oidc_audience=TEST_AUDIENCE,
    )
    app = create_app(settings, key_resolver=lambda _token: signing_key.public_key())
    with TestClient(app) as client:
        yield client


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_the_safe_default_is_real_authentication() -> None:
    assert Settings().auth_mode == "oidc"


def test_no_token_is_401_with_a_bearer_challenge(oidc_client: TestClient) -> None:
    response = oidc_client.get("/me")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_a_garbage_token_is_401_and_the_reason_is_not_leaked(oidc_client: TestClient) -> None:
    response = oidc_client.get("/me", headers=bearer("not.a.jwt"))
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid or expired token"


def test_an_expired_token_is_401(oidc_client: TestClient, signing_key: rsa.RSAPrivateKey) -> None:
    token = mint_token(signing_key, expires_in=-10)
    assert oidc_client.get("/me", headers=bearer(token)).status_code == 401


def test_a_valid_token_identifies_the_user(
    oidc_client: TestClient, signing_key: rsa.RSAPrivateKey
) -> None:
    token = mint_token(signing_key, sub=str(USERS["alice"]))
    response = oidc_client.get("/me", headers=bearer(token))
    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == str(USERS["alice"])
    assert [g["name"] for g in body["groups"]] == ["eng", "sales"]


def test_the_old_identity_header_is_ignored(oidc_client: TestClient) -> None:
    response = oidc_client.get("/me", headers={"X-User-Id": str(USERS["alice"])})
    assert response.status_code == 401


def test_row_level_security_still_decides_what_a_token_can_see(
    oidc_client: TestClient, signing_key: rsa.RSAPrivateKey
) -> None:
    token = mint_token(signing_key, sub=str(USERS["carol"]))
    titles = [
        d["title"] for d in oidc_client.get("/documents", headers=bearer(token)).json()["items"]
    ]
    assert "Sales plan" in titles
    assert "Eng roadmap" not in titles


def test_a_valid_token_for_a_user_not_in_the_directory_cannot_create(
    oidc_client: TestClient, signing_key: rsa.RSAPrivateKey
) -> None:
    token = mint_token(signing_key, sub=UNKNOWN_USER)
    response = oidc_client.post("/documents", json={"title": "ghost"}, headers=bearer(token))
    assert response.status_code == 401
