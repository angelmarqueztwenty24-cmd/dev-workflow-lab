"""The container-engine guard (ADR 0006), tested without any container engine.

The guard asks the machine questions through a `run` function: "what is the Docker context?",
"is anything listening on the Postgres port?". The tests replace that function with a fake
that returns canned answers, so every situation, including the two-engines trap that broke
the first live run of Lab 03, can be reproduced on any machine and in CI.
"""

from collections.abc import Sequence

from labapi.engine import check_after, check_before

PORT = 47102


class FakeMachine:
    """Answers commands from a table. Anything not in the table fails like a missing program."""

    def __init__(
        self,
        *,
        context: str = "colima",
        engine_up: bool = True,
        listener: str = "",
        our_container: str = "",
        container_identity: str = "7000",
        docker_installed: bool = True,
        lsof_installed: bool = True,
    ) -> None:
        self.context = context
        self.engine_up = engine_up
        self.listener = listener
        self.our_container = our_container
        self.container_identity = container_identity
        self.docker_installed = docker_installed
        self.lsof_installed = lsof_installed
        self.calls: list[list[str]] = []

    def __call__(self, command: Sequence[str]) -> tuple[int, str]:
        cmd = list(command)
        self.calls.append(cmd)
        if cmd[0] == "docker" and not self.docker_installed:
            return 127, ""
        if cmd[0] == "lsof":
            return (0, self.listener) if self.lsof_installed else (127, "")
        if cmd[:3] == ["docker", "context", "show"]:
            return 0, self.context
        if cmd[:2] == ["docker", "info"]:
            return (0, "ok") if self.engine_up else (1, "")
        if cmd[:2] == ["docker", "ps"]:
            return 0, self.our_container
        if cmd[:2] == ["docker", "compose"]:
            return (
                (0, self.container_identity)
                if self.our_container or self.container_identity
                else (1, "")
            )
        if cmd[:2] == ["docker", "--version"]:
            return 0, "Docker version 29"
        return 127, ""


def test_a_healthy_pinned_engine_passes() -> None:
    result = check_before(FakeMachine(), pinned="colima", port=PORT)
    assert result.ok
    assert "colima" in result.message


def test_a_missing_docker_cli_is_reported() -> None:
    result = check_before(FakeMachine(docker_installed=False), pinned="colima", port=PORT)
    assert not result.ok
    assert "docker" in result.message and "not installed" in result.message


def test_the_wrong_context_names_both_engines_and_the_fix() -> None:
    result = check_before(FakeMachine(context="desktop-linux"), pinned="colima", port=PORT)
    assert not result.ok
    assert "desktop-linux" in result.message
    assert "colima" in result.message
    assert "DOCKER_CONTEXT=colima" in result.message


def test_an_engine_that_is_not_running_says_how_to_start_it() -> None:
    result = check_before(FakeMachine(engine_up=False), pinned="colima", port=PORT)
    assert not result.ok
    assert "colima start" in result.message


def test_a_port_held_by_something_else_stops_the_start() -> None:
    """Another engine (or any process) already listens on the Postgres port."""
    machine = FakeMachine(listener="74329", our_container="")
    result = check_before(machine, pinned="colima", port=PORT)
    assert not result.ok
    assert str(PORT) in result.message
    assert "docker context ls" in result.message


def test_our_own_container_holding_the_port_is_fine() -> None:
    machine = FakeMachine(listener="74329", our_container="dev-workflow-lab-postgres-1")
    assert check_before(machine, pinned="colima", port=PORT).ok


def test_a_machine_without_lsof_skips_the_port_check() -> None:
    machine = FakeMachine(lsof_installed=False, listener="74329")
    assert check_before(machine, pinned="colima", port=PORT).ok


def test_after_start_the_container_and_the_host_port_must_be_the_same_database() -> None:
    machine = FakeMachine(our_container="dev-workflow-lab-postgres-1", container_identity="7000")
    assert check_after(machine, host_identity=lambda: "7000", pinned="colima", port=PORT).ok


def test_two_databases_behind_one_port_is_the_failure_from_lab_03() -> None:
    """The container in this engine is empty and new; the port is served by another engine."""
    machine = FakeMachine(our_container="dev-workflow-lab-postgres-1", container_identity="7000")
    result = check_after(machine, host_identity=lambda: "5555", pinned="colima", port=PORT)
    assert not result.ok
    assert "7000" in result.message and "5555" in result.message
    assert "another engine" in result.message
    assert "docker context ls" in result.message


def test_a_host_port_nobody_answers_on_is_reported() -> None:
    machine = FakeMachine(our_container="dev-workflow-lab-postgres-1")
    result = check_after(machine, host_identity=lambda: None, pinned="colima", port=PORT)
    assert not result.ok
    assert str(PORT) in result.message
