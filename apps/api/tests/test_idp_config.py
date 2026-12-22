"""The identity provider's configuration is code, so it gets tests.

Keycloak itself is not started here. These tests guard the things that silently break a
login: users that drift from the seed, an issuer that does not match, secrets that sneak in.
"""

import json
import re
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
from labapi.config import DEFAULT_OIDC_ISSUER
from labapi.testing import ROOT, USERS

REALM_FILE = ROOT / "infra" / "keycloak" / "lab-realm.json"
COMPOSE_FILE = ROOT / "infra" / "docker" / "compose.yaml"
GET_TOKEN = ROOT / "scripts" / "get-token.sh"


@pytest.fixture(scope="module")
def realm() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(REALM_FILE.read_text())
    return data


def test_realm_users_match_the_seeded_matrix(realm: dict[str, Any]) -> None:
    by_name = {u["username"]: u["id"] for u in realm["users"]}
    assert by_name == {name: str(uid) for name, uid in USERS.items()}


def test_the_issuer_setting_names_this_realm(realm: dict[str, Any]) -> None:
    assert DEFAULT_OIDC_ISSUER.endswith(f"/realms/{realm['realm']}")


def test_the_issuer_port_is_the_one_compose_publishes() -> None:
    port = re.search(r":(\d+)/realms/", DEFAULT_OIDC_ISSUER)
    assert port is not None
    assert f"127.0.0.1:${{LAB_IDP_PORT:-{port.group(1)}}}:8080" in COMPOSE_FILE.read_text()


def test_the_idp_is_opt_in_and_bound_to_localhost() -> None:
    text = COMPOSE_FILE.read_text()
    idp = text[text.index("  idp:") :]
    assert 'profiles: ["idp"]' in idp
    assert "127.0.0.1:" in idp.split("ports:")[1].split("\n")[1]


def test_the_cli_client_is_public_and_gets_the_api_audience(realm: dict[str, Any]) -> None:
    client = next(c for c in realm["clients"] if c["clientId"] == "lab-cli")
    assert client["publicClient"] is True
    assert client["directAccessGrantsEnabled"] is True
    mappers = client["protocolMappers"]
    assert any(
        m["protocolMapper"] == "oidc-audience-mapper"
        and m["config"]["included.custom.audience"] == "lab-api"
        and m["config"]["access.token.claim"] == "true"
        for m in mappers
    )


def test_the_bff_client_is_confidential_code_flow_with_pkce(realm: dict[str, Any]) -> None:
    client = next(c for c in realm["clients"] if c["clientId"] == "lab-bff")
    assert client["publicClient"] is False
    assert client["standardFlowEnabled"] is True
    # Nothing else: no password grant, no implicit flow, no service account.
    assert client["directAccessGrantsEnabled"] is False
    assert client["implicitFlowEnabled"] is False
    assert client["serviceAccountsEnabled"] is False
    # The IdP refuses a login without a S256 challenge, whatever the client sends.
    assert client["attributes"]["pkce.code.challenge.method"] == "S256"


def test_the_bff_client_redirects_only_to_the_two_exact_callbacks(realm: dict[str, Any]) -> None:
    client = next(c for c in realm["clients"] if c["clientId"] == "lab-bff")
    # 47105 is the web app (Vite proxies /auth to the BFF); 47104 is the BFF reached directly.
    assert client["redirectUris"] == [
        "http://127.0.0.1:47105/auth/callback",
        "http://127.0.0.1:47104/auth/callback",
    ]
    assert not any("*" in uri for uri in client["redirectUris"])
    assert client.get("webOrigins", []) == []


def test_the_bff_client_gets_the_api_audience(realm: dict[str, Any]) -> None:
    client = next(c for c in realm["clients"] if c["clientId"] == "lab-bff")
    assert any(
        m["protocolMapper"] == "oidc-audience-mapper"
        and m["config"]["included.custom.audience"] == "lab-api"
        and m["config"]["access.token.claim"] == "true"
        for m in client["protocolMappers"]
    )


def test_the_bff_dev_secret_in_the_realm_matches_the_bff_default(realm: dict[str, Any]) -> None:
    client = next(c for c in realm["clients"] if c["clientId"] == "lab-bff")
    config = (ROOT / "apps" / "bff" / "src" / "config.ts").read_text()
    assert client["secret"] == "lab-bff-dev-secret"
    assert 'clientSecret: env.LAB_BFF_CLIENT_SECRET ?? "lab-bff-dev-secret"' in config


def test_the_realm_holds_no_secrets(realm: dict[str, Any]) -> None:
    raw = REALM_FILE.read_text()
    assert "PRIVATE KEY" not in raw
    # The one allowed secret is the throwaway dev secret of the BFF client, and only that one.
    secrets = [c["secret"] for c in realm["clients"] if "secret" in c]
    assert secrets == ["lab-bff-dev-secret"]
    passwords = {c["value"] for u in realm["users"] for c in u["credentials"]}
    assert passwords == {"lab-dev"}


# --- scripts/get-token.sh, against a fake token endpoint -----------------------------------


class _FakeIdp(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        form = self.rfile.read(length).decode()
        ok = "username=alice" in form and "password=lab-dev" in form and "client_id=lab-cli" in form
        self.send_response(200 if ok else 401)
        self.end_headers()
        self.wfile.write(json.dumps({"access_token": "fake.jwt.token"} if ok else {}).encode())

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def fake_issuer() -> Any:
    server = HTTPServer(("127.0.0.1", 0), _FakeIdp)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}/realms/lab"
    server.shutdown()


def run_get_token(issuer: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(GET_TOKEN), *args],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin", "LAB_OIDC_ISSUER": issuer},
    )


def test_get_token_prints_only_the_access_token(fake_issuer: str) -> None:
    done = run_get_token(fake_issuer, "alice")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "fake.jwt.token"


def test_get_token_fails_for_a_user_the_provider_refuses(fake_issuer: str) -> None:
    done = run_get_token(fake_issuer, "mallory")
    assert done.returncode != 0
    assert "No such file" not in done.stderr  # it ran, and the provider said no


def test_get_token_needs_a_username(fake_issuer: str) -> None:
    done = run_get_token(fake_issuer)
    assert done.returncode != 0
    assert "usage" in done.stderr


def test_idp_reset_recreates_only_the_identity_provider() -> None:
    """A container that points at a deleted Docker network cannot start. The fix is to remove
    and recreate that one container. It must never touch Postgres or its data."""
    justfile = (ROOT / "justfile").read_text()
    assert re.search(r"^idp-reset: idp-down idp-up$", justfile, re.M)
    down = justfile[justfile.index("idp-down:") :].split("\n\n")[0]
    assert "--profile idp rm -sf idp" in down
    assert "{{compose}} down" not in justfile  # `compose down` removes every container
