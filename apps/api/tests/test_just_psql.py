"""`just psql` hands each argument to psql exactly as typed.

`just` pastes `{{args}}` back into a shell command line, which splits and re-parses it: a query
with parentheses or spaces broke the shell, and the example in the justfile's own comment failed.
Positional arguments keep every argument whole. The test puts a stand-in `docker` first on the
PATH that prints one argument per line, so no container is needed.
"""

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest
from labapi.testing import ROOT

pytestmark = pytest.mark.skipif(shutil.which("just") is None, reason="just is not installed")


def run_psql(tmp_path: Path, *args: str) -> list[str]:
    fake = tmp_path / "docker"
    fake.write_text('#!/bin/sh\nfor a in "$@"; do printf "%s\\n" "$a"; done\n')
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    env = os.environ | {"PATH": f"{tmp_path}:{os.environ['PATH']}"}
    out = subprocess.run(
        ["just", "psql", *args], cwd=ROOT, env=env, capture_output=True, text=True, check=True
    ).stdout
    return out.splitlines()


def test_a_query_with_parentheses_reaches_psql_as_one_argument(tmp_path: Path) -> None:
    lines = run_psql(tmp_path, "-c", "select count(*) from outbox_events")
    assert lines[-2:] == ["-c", "select count(*) from outbox_events"]


def test_quotes_and_spaces_survive(tmp_path: Path) -> None:
    lines = run_psql(tmp_path, "-c", "select 'a b' as x")
    assert lines[-1] == "select 'a b' as x"


def test_no_arguments_still_opens_a_session(tmp_path: Path) -> None:
    lines = run_psql(tmp_path)
    assert lines[-1] == "labdb"
