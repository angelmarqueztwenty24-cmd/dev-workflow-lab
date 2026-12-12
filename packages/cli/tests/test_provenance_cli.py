"""CLI tests for `lab provenance`. Real git repo in a temp dir, real API, real Postgres."""

import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from labapi.testing import USERS
from labcli import main as cli
from labcli._client import AuthenticatedClient
from typer.testing import CliRunner, Result

TRACE = "trc_20261211_a1b2"


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "config", "user.name", "Agent Bot")
    git(tmp_path, "config", "user.email", "bot@example.com")
    git(tmp_path, "config", "commit.gpgsign", "false")
    return tmp_path


def commit(repo: Path, message: str) -> str:
    (repo / "f.txt").write_text(message)
    git(repo, "add", "f.txt")
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def run_as(api_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Result]:
    def run(user: str, *args: str) -> Result:
        def build(api_url: str, user_id: str | None) -> AuthenticatedClient:
            client = AuthenticatedClient(
                base_url="http://testserver",
                token=user_id or "",
                prefix="",
                auth_header_name="X-User-Id",
            )
            api_client.headers["X-User-Id"] = user_id or ""
            return client.set_httpx_client(api_client)

        monkeypatch.setattr(cli, "build_client", build)
        return CliRunner().invoke(cli.app, ["--user", str(USERS[user]), *args])

    return run


def test_record_commit_then_trace_shows_the_event(
    repo: Path, run_as: Callable[..., Result]
) -> None:
    commit(repo, "first")
    head = commit(repo, f"feat: thing\n\nTrace-ID: {TRACE}\nTask-ID: ENG-482")
    recorded = run_as("alice", "provenance", "record-commit", "HEAD", "--repo", str(repo))
    assert recorded.exit_code == 0, recorded.output
    assert head[:7] in recorded.output
    timeline = run_as("bob", "provenance", "trace", TRACE)
    assert timeline.exit_code == 0, timeline.output
    assert "commit" in timeline.output
    assert head[:7] in timeline.output
    assert "ENG-482" in timeline.output


def test_record_commit_sends_the_parent_as_base_sha(
    repo: Path, run_as: Callable[..., Result]
) -> None:
    parent = commit(repo, "first")
    commit(repo, f"feat: thing\n\nTrace-ID: {TRACE}")
    run_as("alice", "provenance", "record-commit", "--repo", str(repo))
    timeline = run_as("alice", "--json", "provenance", "trace", TRACE)
    assert parent in timeline.output


def test_a_commit_without_a_trace_id_is_refused(repo: Path, run_as: Callable[..., Result]) -> None:
    commit(repo, "no trailers here")
    result = run_as("alice", "provenance", "record-commit", "--repo", str(repo))
    assert result.exit_code == 1
    assert "Trace-ID" in result.output


def test_an_empty_trace_prints_a_clear_message_and_succeeds(
    run_as: Callable[..., Result],
) -> None:
    result = run_as("alice", "provenance", "trace", "trc_nothing_here")
    assert result.exit_code == 0, result.output
    assert "no events" in result.output
