"""This repo owns the host ports 47100-47199 and nothing outside that block.

Other projects on the same machine use 5432, 8000, 8080, 3000 and the like. The block sits
below the operating system's ephemeral range (49152 and up), so an outgoing connection can
never grab one of our ports either. `infra/ports.env` is the registry; every place that needs
a port must agree with it, and these tests fail when one drifts.
"""

import re
from pathlib import Path

import pytest
from labapi.config import DEFAULT_DATABASE_URL, DEFAULT_OIDC_ISSUER
from labapi.db_admin import DEFAULT_ADMIN_URL
from labapi.testing import ROOT

BLOCK = range(47100, 47200)
REGISTRY = ROOT / "infra" / "ports.env"

# Where a host port may be written down. CI is excluded on purpose: a GitHub runner is a
# fresh machine with nothing else on it, so it keeps the stock 5432.
CHECKED_FILES = [
    ROOT / "infra" / "docker" / "compose.yaml",
    ROOT / "apps" / "api" / "src" / "labapi" / "config.py",
    ROOT / "apps" / "api" / "src" / "labapi" / "db_admin.py",
    ROOT / "packages" / "cli" / "src" / "labcli" / "main.py",
    ROOT / "justfile",
    ROOT / "scripts" / "get-token.sh",
    ROOT / "scripts" / "wait-for-idp.sh",
    ROOT / "apps" / "bff" / "src" / "config.ts",
    ROOT / "apps" / "web" / "vite.config.ts",
]

LOCAL_PORT = re.compile(r"127\.0\.0\.1:(?:\$\{\w+:-)?(\d+)")


@pytest.fixture(scope="module")
def registry() -> dict[str, int]:
    pairs = (
        line.split("=", 1)
        for line in REGISTRY.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    )
    return {key.strip(): int(value) for key, value in pairs}


def port_of(url: str) -> int:
    match = re.search(r"127\.0\.0\.1:(\d+)", url)
    assert match is not None, url
    return int(match.group(1))


def text(path: Path) -> str:
    return path.read_text()


def test_the_registry_names_seven_services_inside_the_block(registry: dict[str, int]) -> None:
    assert set(registry) == {
        "LAB_PORT_API",
        "LAB_PORT_PG",
        "LAB_PORT_IDP",
        "LAB_PORT_BFF",
        "LAB_PORT_WEB",
        "LAB_PORT_KUBE_HTTP",
        "LAB_PORT_KAFKA",
    }
    assert all(port in BLOCK for port in registry.values())
    assert len(set(registry.values())) == 7


def test_the_bff_defaults_use_the_registered_ports(registry: dict[str, int]) -> None:
    bff = registry["LAB_PORT_BFF"]
    config = text(ROOT / "apps" / "bff" / "src" / "config.ts")
    assert f"127.0.0.1:{bff}" in config
    assert f"127.0.0.1:{registry['LAB_PORT_API']}" in config
    assert f"127.0.0.1:{registry['LAB_PORT_IDP']}/realms/lab" in config
    # Since Lab 05 the browser enters through the web app, so that is the public address.
    assert f"127.0.0.1:{registry['LAB_PORT_WEB']}" in config


def test_the_web_dev_server_listens_on_its_port_and_proxies_to_the_bff(
    registry: dict[str, int],
) -> None:
    vite = text(ROOT / "apps" / "web" / "vite.config.ts")
    assert f"?? {registry['LAB_PORT_WEB']}" in vite
    assert f"127.0.0.1:{registry['LAB_PORT_BFF']}" in vite
    assert 'host: "127.0.0.1"' in vite
    # The browser only ever talks to one origin: both prefixes go through the proxy.
    assert '"/auth"' in vite and '"/api"' in vite


def test_every_127_0_0_1_port_in_the_repo_is_inside_the_block() -> None:
    found = {
        (path.name, int(port)) for path in CHECKED_FILES for port in LOCAL_PORT.findall(text(path))
    }
    assert found, "expected to find at least one port"
    assert {entry for entry in found if entry[1] not in BLOCK} == set()


def test_the_database_defaults_use_the_postgres_port(registry: dict[str, int]) -> None:
    assert port_of(DEFAULT_DATABASE_URL) == registry["LAB_PORT_PG"]
    assert port_of(DEFAULT_ADMIN_URL) == registry["LAB_PORT_PG"]


def test_the_issuer_default_uses_the_identity_provider_port(registry: dict[str, int]) -> None:
    assert port_of(DEFAULT_OIDC_ISSUER) == registry["LAB_PORT_IDP"]


def test_the_cli_default_url_and_the_dev_server_use_the_api_port(
    registry: dict[str, int],
) -> None:
    api = registry["LAB_PORT_API"]
    assert f"http://127.0.0.1:{api}" in text(
        ROOT / "packages" / "cli" / "src" / "labcli" / "main.py"
    )
    assert f"--port {api}" in text(ROOT / "justfile")


def test_compose_publishes_the_registered_ports_on_localhost_only(
    registry: dict[str, int],
) -> None:
    compose = text(ROOT / "infra" / "docker" / "compose.yaml")
    assert f"127.0.0.1:${{LAB_PG_PORT:-{registry['LAB_PORT_PG']}}}:5432" in compose
    assert f"127.0.0.1:${{LAB_IDP_PORT:-{registry['LAB_PORT_IDP']}}}:8080" in compose
    published = re.findall(r'^\s*-\s*"([^"]+:\d+)"\s*$', compose, flags=re.MULTILINE)
    assert published and all(entry.startswith("127.0.0.1:") for entry in published)


def test_the_scripts_default_to_the_identity_provider_port(registry: dict[str, int]) -> None:
    for name in ("get-token.sh", "wait-for-idp.sh"):
        assert f"127.0.0.1:{registry['LAB_PORT_IDP']}/realms/lab" in text(ROOT / "scripts" / name)
