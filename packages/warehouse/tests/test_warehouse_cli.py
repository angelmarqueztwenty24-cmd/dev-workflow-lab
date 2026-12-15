"""The warehouse command line: `python -m labwh sync` and `python -m labwh report --user NAME`.

Runs in-process against the test database and a throwaway warehouse file, so the whole path
(outbox, worker, DuckDB file, report) is exercised the way a person would run it.
"""

from pathlib import Path

import psycopg
import pytest
from labwh.cli import main


@pytest.fixture
def env(
    monkeypatch: pytest.MonkeyPatch, admin_conninfo: str, app_conninfo: str, tmp_path: Path
) -> Path:
    path = tmp_path / "warehouse.duckdb"
    monkeypatch.setenv("LAB_DATABASE_ADMIN_URL", admin_conninfo)
    monkeypatch.setenv("LAB_DATABASE_URL", app_conninfo)
    monkeypatch.setenv("LAB_WAREHOUSE_PATH", str(path))
    return path


@pytest.fixture
def activity(admin_conninfo: str, seeded: None) -> None:
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        conn.execute("UPDATE documents SET title = title")  # one event per matrix document


def test_sync_reports_how_many_events_it_delivered(
    env: Path, activity: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["sync"]) == 0
    assert "delivered 5 events" in capsys.readouterr().out
    assert env.exists()
    assert main(["sync"]) == 0
    assert "delivered 0 events" in capsys.readouterr().out


def test_report_shows_group_names_and_counts_for_that_user(
    env: Path, activity: None, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["sync"])
    capsys.readouterr()
    assert main(["report", "--user", "carol"]) == 0
    out = capsys.readouterr().out
    assert "sales" in out
    assert "eng" not in out  # carol is not in eng


def test_report_for_an_unknown_user_fails_without_printing_data(
    env: Path, activity: None, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["sync"])
    capsys.readouterr()
    assert main(["report", "--user", "mallory"]) == 1
    captured = capsys.readouterr()
    assert "unknown user" in captured.err
    assert captured.out == ""


def test_report_before_any_sync_says_so(
    env: Path, activity: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["report", "--user", "alice"]) == 1
    assert "no warehouse yet" in capsys.readouterr().err


def test_replay_rebuilds_a_deleted_warehouse_from_the_outbox(
    env: Path, activity: None, capsys: pytest.CaptureFixture[str]
) -> None:
    """The warehouse is disposable: the outbox keeps the history it is rebuilt from."""
    main(["sync"])
    env.unlink()
    capsys.readouterr()
    assert main(["sync"]) == 0
    assert "delivered 0 events" in capsys.readouterr().out  # published rows are not resent
    assert main(["sync", "--replay"]) == 0
    assert "delivered 5 events" in capsys.readouterr().out
    assert main(["report", "--user", "carol"]) == 0
    assert "sales" in capsys.readouterr().out
