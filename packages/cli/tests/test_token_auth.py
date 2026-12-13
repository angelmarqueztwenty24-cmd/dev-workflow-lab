"""The CLI authenticating with a bearer token instead of the dev identity header."""

from collections.abc import Callable

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from labapi.testing import USERS, mint_token
from labcli import main as cli
from labcli._client import AuthenticatedClient
from typer.testing import CliRunner, Result


def test_the_bearer_client_sends_an_authorization_header() -> None:
    client = cli.build_bearer_client("http://example.test", "tok123")
    assert client.get_httpx_client().headers["Authorization"] == "Bearer tok123"


@pytest.fixture
def run_with_token(
    oidc_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., Result]:
    def run(*args: str, env: dict[str, str] | None = None) -> Result:
        def build(api_url: str, token: str) -> AuthenticatedClient:
            # Same trick as the other CLI tests: an in-process client, header set by hand.
            oidc_client.headers["Authorization"] = f"Bearer {token}"
            return AuthenticatedClient(base_url="http://testserver", token=token).set_httpx_client(
                oidc_client
            )

        monkeypatch.setattr(cli, "build_bearer_client", build)
        return CliRunner().invoke(cli.app, list(args), env=env)

    return run


def test_whoami_with_a_token_flag(
    run_with_token: Callable[..., Result], signing_key: rsa.RSAPrivateKey
) -> None:
    token = mint_token(signing_key, sub=str(USERS["alice"]))
    result = run_with_token("--token", token, "whoami")
    assert result.exit_code == 0, result.output
    assert str(USERS["alice"]) in result.output


def test_the_token_can_come_from_the_environment(
    run_with_token: Callable[..., Result], signing_key: rsa.RSAPrivateKey
) -> None:
    token = mint_token(signing_key, sub=str(USERS["bob"]))
    result = run_with_token("whoami", env={"LAB_TOKEN": token})
    assert result.exit_code == 0, result.output
    assert str(USERS["bob"]) in result.output


def test_a_rejected_token_is_a_readable_error(run_with_token: Callable[..., Result]) -> None:
    result = run_with_token("--token", "not.a.jwt", "whoami")
    assert result.exit_code == 1
    assert "401" in result.output


def test_no_credentials_explains_both_ways_to_sign_in() -> None:
    result = CliRunner().invoke(cli.app, ["whoami"], env={"LAB_TOKEN": "", "LAB_USER_ID": ""})
    assert result.exit_code == 2
    assert "--token" in result.output
