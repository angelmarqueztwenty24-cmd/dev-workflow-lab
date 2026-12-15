"""The guard only helps if the repo is wired to it. These tests read the real files.

- the `justfile` pins the Docker context for every recipe, so `docker context use` elsewhere
  on the machine cannot send this repo's containers to another engine;
- every recipe that starts containers runs the guard first, and `db-up` checks the result after;
- `mise.toml` carries the same pin for people who activate mise in their shell.
"""

import json
import shutil
import subprocess
import tomllib
from typing import Any

import pytest
from labapi.testing import ROOT

pytestmark = pytest.mark.skipif(shutil.which("just") is None, reason="just is not installed")


def justfile() -> dict[str, Any]:
    """The parsed justfile, as `just --dump --dump-format json` reports it."""
    out = subprocess.run(
        ["just", "--dump", "--dump-format", "json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    parsed: dict[str, Any] = json.loads(out)
    return parsed


def dependencies(name: str) -> list[str]:
    return [dep["recipe"] for dep in justfile()["recipes"][name]["dependencies"]]


def body(name: str) -> str:
    """A recipe's command lines flattened to one string, good enough for substring checks."""
    return json.dumps(justfile()["recipes"][name]["body"])


def test_the_justfile_exports_a_pinned_docker_context() -> None:
    pin = justfile()["assignments"]["DOCKER_CONTEXT"]
    assert pin["export"] is True
    assert "colima" in json.dumps(pin["value"])  # the default
    assert "LAB_DOCKER_CONTEXT" in json.dumps(pin["value"])  # the override


def test_there_is_an_engine_recipe_that_runs_the_before_check() -> None:
    assert "labapi.engine before" in body("engine")


@pytest.mark.parametrize("name", ["db-up", "idp-up"])
def test_recipes_that_start_containers_run_the_guard_first(name: str) -> None:
    assert dependencies(name) == ["engine"]


def test_db_up_checks_that_container_and_host_port_are_one_database() -> None:
    text = body("db-up")
    assert "up -d --wait" in text
    assert text.index("up -d --wait") < text.index("labapi.engine after")


def test_there_is_a_psql_recipe_that_goes_through_the_pinned_engine() -> None:
    text = body("psql")
    assert "exec -T postgres psql" in text


def test_mise_pins_the_same_context() -> None:
    mise = tomllib.loads((ROOT / "mise.toml").read_text())
    assert mise["env"]["DOCKER_CONTEXT"] == "colima"
