"""The local Kubernetes cluster is configured in this repo, and cannot be confused with another.

Angel's machine already has a kind cluster named `lab` from another project, and `kubectl`'s
current context points at it. A bare `kubectl apply` in this repo would change that cluster.
So every Kubernetes command here names its cluster explicitly, the cluster has its own name,
and its config (sized for an 8 GiB Colima VM) lives under `infra/k8s`.
"""

import json
import re
import shutil
import subprocess
from typing import Any

import pytest
from labapi.testing import ROOT

KIND_CONFIG = ROOT / "infra" / "k8s" / "kind-config.yaml"
CLUSTER = "dwl"


def justfile() -> dict[str, Any]:
    out = subprocess.run(
        ["just", "--dump", "--dump-format", "json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    parsed: dict[str, Any] = json.loads(out)
    return parsed


def recipe_lines(name: str) -> list[str]:
    lines: list[str] = []
    for line in justfile()["recipes"][name]["body"]:
        lines.append("".join(part if isinstance(part, str) else "{{x}}" for part in line))
    return lines


needs_just = pytest.mark.skipif(shutil.which("just") is None, reason="just is not installed")


def test_the_kind_config_is_small_enough_for_an_8_gib_vm() -> None:
    config = KIND_CONFIG.read_text()
    assert len(re.findall(r"role:\s*control-plane", config)) == 1
    assert len(re.findall(r"role:\s*worker", config)) == 1


def test_the_kind_config_publishes_two_ports_on_loopback_inside_the_block() -> None:
    config = KIND_CONFIG.read_text()
    assert re.search(r'listenAddress:\s*"127\.0\.0\.1"', config)
    host_ports = [int(p) for p in re.findall(r"hostPort:\s*(\d+)", config)]
    assert host_ports == [47180, 47181]
    assert re.search(r"containerPort:\s*30080", config)
    assert re.search(r"containerPort:\s*30081", config)


def test_the_config_never_names_the_other_projects_cluster() -> None:
    config = KIND_CONFIG.read_text()
    assert not re.search(r"^name:\s*lab\s*$", config, re.MULTILINE)
    assert "kind-lab" not in config


@needs_just
@pytest.mark.parametrize("recipe", ["kube-up", "kube-down", "kube-status"])
def test_the_cluster_recipes_exist_and_name_the_cluster(recipe: str) -> None:
    lines = [line for line in recipe_lines(recipe) if re.search(r"\b(kind|kubectl)\b", line)]
    assert lines, f"{recipe} should run kind or kubectl"
    for line in lines:
        if "kind " in line:
            assert f"--name {CLUSTER}" in line or "--name {{x}}" in line, line
        if "kubectl " in line:
            assert f"--context kind-{CLUSTER}" in line or "--context {{x}}" in line, line


@needs_just
def test_every_kubectl_and_helm_line_in_the_justfile_pins_its_context() -> None:
    offenders: list[str] = []
    for name, recipe in justfile()["recipes"].items():
        for line in recipe_lines(name):
            if re.search(r"\bkubectl\b", line) and "--context" not in line:
                offenders.append(f"{name}: {line}")
            if re.search(r"\bhelm\b", line) and "--kube-context" not in line:
                offenders.append(f"{name}: {line}")
        del recipe
    assert offenders == []


@needs_just
def test_cluster_creation_checks_the_container_engine_first() -> None:
    deps = [dep["recipe"] for dep in justfile()["recipes"]["kube-up"]["dependencies"]]
    assert "engine" in deps


@needs_just
def test_the_repo_has_its_own_kubeconfig_so_the_global_one_is_never_touched() -> None:
    # `kind create cluster` rewrites ~/.kube/config and makes the new cluster current. That
    # would silently redirect a bare `kubectl` in every other project on this machine.
    assignments = justfile()["assignments"]
    assert "KUBECONFIG" in assignments
    assert assignments["KUBECONFIG"]["export"] is True
    gitignore = (ROOT / ".gitignore").read_text().splitlines()
    assert ".kube/" in gitignore


@needs_just
def test_kube_up_creates_the_kubeconfig_folder_first() -> None:
    first = recipe_lines("kube-up")[0]
    assert "mkdir -p .kube" in first
