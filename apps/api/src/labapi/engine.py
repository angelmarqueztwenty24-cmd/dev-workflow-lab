"""Guard against the container-engine trap (ADR 0006).

A Mac can run several Docker engines (Docker Desktop, Colima, ...) and the `docker` CLI talks to
whichever "context" is current. Starting Colima changes the current context on its own. The
result, seen in the first live run of Lab 03: `docker compose` created a second, empty Postgres
in one engine while the host port was still served by the first, and nothing reported an error.

Two checks, run by `just`:

- `before`: before starting containers. Is `docker` there, is the engine answering, is it the
  pinned one, and is the Postgres port free or already ours?
- `after`: after `just db-up`. Is the database inside this engine's container the same database
  that answers on the host port? (Same `system_identifier` means the same cluster.)

The checks talk to the machine through a `run` function. Tests give it canned answers, so they
need no engine. This is "ports and adapters" at its smallest: logic here, I/O injected.
"""

import argparse
import os
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import psycopg

from .db_admin import admin_url

Runner = Callable[[Sequence[str]], tuple[int, str]]

COMPOSE_FILE = "infra/docker/compose.yaml"
DEFAULT_CONTEXT = "colima"
DEFAULT_PG_PORT = 47102
IDENTITY_SQL = "select system_identifier from pg_control_system()"


@dataclass(frozen=True)
class Result:
    ok: bool
    message: str


def run_command(command: Sequence[str]) -> tuple[int, str]:
    """The real runner: (exit code, stdout). A missing program is exit code 127."""
    try:
        done = subprocess.run(list(command), capture_output=True, text=True, timeout=30)
    except FileNotFoundError:
        return 127, ""
    except subprocess.TimeoutExpired:
        return 124, ""
    return done.returncode, done.stdout.strip()


def _other_engines_hint(pinned: str) -> str:
    return (
        "Probably another engine is serving it. List engines with `docker context ls`, then stop "
        f"the other one's copy: `docker --context <other> compose -f {COMPOSE_FILE} down` "
        f"(the pinned engine is '{pinned}')."
    )


def check_before(run: Runner, *, pinned: str, port: int) -> Result:
    code, _ = run(["docker", "--version"])
    if code != 0:
        return Result(False, "docker is not installed (or not on PATH). Install it, then retry.")

    _, current = run(["docker", "context", "show"])
    if current != pinned:
        return Result(
            False,
            f"docker context is '{current}' but this repo is pinned to '{pinned}'. "
            "Run the recipe through `just` (it sets the pin), "
            f"or `export DOCKER_CONTEXT={pinned}`.",
        )

    code, _ = run(["docker", "info"])
    if code != 0:
        return Result(
            False,
            f"the '{pinned}' engine is not answering. Start it (for Colima: `colima start`).",
        )

    code, listener = run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"])
    if code != 127 and listener:  # 127 = no lsof here: skip the port check
        _, ours = run(["docker", "ps", "--filter", f"publish={port}", "--format", "{{.Names}}"])
        if not ours:
            return Result(
                False,
                f"port {port} is already in use (process {listener.splitlines()[0]}) and it is not "
                f"a container of the '{pinned}' engine. {_other_engines_hint(pinned)}",
            )

    return Result(True, f"engine: {pinned}, reachable")


def check_after(
    run: Runner, *, host_identity: Callable[[], str | None], pinned: str, port: int
) -> Result:
    code, inside = run(
        [
            "docker", "compose", "-f", COMPOSE_FILE, "exec", "-T", "postgres",
            "psql", "-U", "postgres", "-d", "labdb", "-Atc", IDENTITY_SQL,
        ]
    )  # fmt: skip
    if code != 0 or not inside:
        return Result(False, f"the postgres container in '{pinned}' is not answering.")

    outside = host_identity()
    if outside is None:
        return Result(False, f"nothing answers as Postgres on host port {port}.")

    if outside != inside:
        return Result(
            False,
            f"two different databases: the container in '{pinned}' is cluster {inside}, but host "
            f"port {port} reaches cluster {outside}. {_other_engines_hint(pinned)}",
        )
    return Result(True, f"database ok: container and host port {port} are cluster {inside}")


def host_identity() -> str | None:
    try:
        with psycopg.connect(admin_url(), connect_timeout=5) as conn:
            row = conn.execute(IDENTITY_SQL).fetchone()
    except psycopg.Error:
        return None
    return None if row is None else str(row[0])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="labapi.engine", description="container engine guard")
    parser.add_argument("phase", choices=["before", "after"])
    args = parser.parse_args(argv)
    pinned = os.environ.get("LAB_DOCKER_CONTEXT", DEFAULT_CONTEXT)
    port = int(os.environ.get("LAB_PG_PORT", DEFAULT_PG_PORT))
    if args.phase == "before":
        result = check_before(run_command, pinned=pinned, port=port)
    else:
        result = check_after(run_command, host_identity=host_identity, pinned=pinned, port=port)
    print(result.message, file=sys.stdout if result.ok else sys.stderr)
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
