"""Tests for scripts/stamp-trace-id.sh, the commit-msg hook that adds a Trace-ID trailer."""

import re
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "stamp-trace-id.sh"
TRAILER = re.compile(r"^Trace-ID: (trc_[a-z0-9_]{4,60})$", re.MULTILINE)


def stamp(tmp_path: Path, message: str, env: dict[str, str] | None = None) -> str:
    msg = tmp_path / "COMMIT_EDITMSG"
    msg.write_text(message)
    subprocess.run(
        ["bash", str(SCRIPT), str(msg)],
        check=True,
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin", **(env or {})},
    )
    return msg.read_text()


@pytest.fixture(autouse=True)
def _git_repo(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)


def test_adds_a_valid_trace_id_when_missing(tmp_path: Path) -> None:
    assert TRAILER.search(stamp(tmp_path, "feat: thing\n"))


def test_keeps_an_existing_trace_id_and_does_not_duplicate_it(tmp_path: Path) -> None:
    message = "feat: thing\n\nTrace-ID: trc_20261211_keep\n"
    result = stamp(tmp_path, message)
    assert result.count("Trace-ID:") == 1
    assert "trc_20261211_keep" in result


def test_running_twice_is_idempotent(tmp_path: Path) -> None:
    once = stamp(tmp_path, "feat: thing\n")
    assert stamp(tmp_path, once).count("Trace-ID:") == 1


def test_the_env_override_wins(tmp_path: Path) -> None:
    result = stamp(tmp_path, "feat: thing\n", {"LAB_TRACE_ID": "trc_20261211_envv"})
    assert "Trace-ID: trc_20261211_envv" in result


def test_an_invalid_env_override_is_rejected(tmp_path: Path) -> None:
    msg = tmp_path / "COMMIT_EDITMSG"
    msg.write_text("feat: thing\n")
    done = subprocess.run(
        ["bash", str(SCRIPT), str(msg)],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin:/usr/local/bin", "LAB_TRACE_ID": "BAD ID"},
        capture_output=True,
        text=True,
    )
    assert done.returncode != 0
    assert "LAB_TRACE_ID" in done.stderr
