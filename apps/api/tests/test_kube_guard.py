"""The Kubernetes prerequisite guard, tested without Colima.

Lab 06's first live run failed after four minutes: with another kind cluster already running,
the Colima VM's `fs.inotify.max_user_instances` (default 128) ran out, and the second cluster's
worker kubelet never became healthy. The guard reads that limit first and says what to do,
instead of letting `kind` fail slowly. Like the engine guard, it asks the machine through an
injected `run` function.
"""

import json
import shutil
import subprocess
from collections.abc import Callable, Sequence

import pytest
from labapi.kube import check_vm
from labapi.testing import ROOT


def machine(
    answer: tuple[int, str], *, calls: list[list[str]] | None = None
) -> Callable[[Sequence[str]], tuple[int, str]]:
    def run(command: Sequence[str]) -> tuple[int, str]:
        if calls is not None:
            calls.append(list(command))
        return answer

    return run


def test_a_high_enough_limit_passes() -> None:
    result = check_vm(machine((0, "1024")), context="colima")
    assert result.ok
    assert "1024" in result.message


def test_the_default_of_128_is_refused_with_the_fix() -> None:
    result = check_vm(machine((0, "128")), context="colima")
    assert not result.ok
    assert "fs.inotify.max_user_instances" in result.message
    assert "colima ssh -- sudo sysctl -w fs.inotify.max_user_instances=1024" in result.message
    assert "provision" in result.message


def test_the_minimum_itself_passes_and_one_below_fails() -> None:
    assert check_vm(machine((0, "512")), context="colima").ok
    assert not check_vm(machine((0, "511")), context="colima").ok


def test_it_asks_the_colima_vm_not_the_mac() -> None:
    calls: list[list[str]] = []
    check_vm(machine((0, "1024"), calls=calls), context="colima")
    assert calls == [["colima", "ssh", "--", "sysctl", "-n", "fs.inotify.max_user_instances"]]


def test_another_engine_is_skipped_not_failed() -> None:
    calls: list[list[str]] = []
    result = check_vm(machine((0, "1"), calls=calls), context="desktop-linux")
    assert result.ok
    assert calls == []
    assert "desktop-linux" in result.message


def test_a_missing_colima_binary_is_skipped_with_a_hint() -> None:
    result = check_vm(machine((127, "")), context="colima")
    assert result.ok
    assert "could not read" in result.message


def test_an_unreadable_answer_does_not_block_but_points_at_the_adr() -> None:
    result = check_vm(machine((0, "not a number")), context="colima")
    assert result.ok
    assert "ADR 0010" in result.message


@pytest.mark.skipif(shutil.which("just") is None, reason="just is not installed")
def test_kube_up_runs_the_guard_first() -> None:
    out = subprocess.run(
        ["just", "--dump", "--dump-format", "json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    recipes = json.loads(out)["recipes"]
    deps = [dep["recipe"] for dep in recipes["kube-up"]["dependencies"]]
    assert deps == ["engine", "kube-prereqs"]
    assert "labapi.kube" in json.dumps(recipes["kube-prereqs"]["body"])
