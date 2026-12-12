"""SQL-level proof that the provenance log is append-only and tamper-resistant.

Like test_rls_sql.py, these connect as app_user, the role the API uses. The rules under test:
anyone signed in can read the log, you can only add events as yourself, and nobody (through
this role) can change or delete an event once written.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

import psycopg
import pytest
from labapi.testing import USERS

TRACE = "trc_20261211_a1b2"
HEAD = "3b9e44a1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7"


@contextmanager
def as_user(app_conninfo: str, user_id: UUID | None) -> Iterator[psycopg.Connection]:
    """A connection acting as one user, inside a transaction that is always rolled back."""
    with psycopg.connect(app_conninfo) as conn, conn.transaction(force_rollback=True):
        if user_id is not None:
            conn.execute("SELECT set_config('app.user_id', %s, true)", (str(user_id),))
        yield conn


def record(conn: psycopg.Connection, actor: UUID, **overrides: object) -> None:
    values: dict[str, object] = {
        "trace_id": TRACE,
        "kind": "commit",
        "actor_id": actor,
        "head_sha": HEAD,
    }
    values.update(overrides)
    columns = ", ".join(values)
    marks = ", ".join(["%s"] * len(values))
    conn.execute(
        f"INSERT INTO provenance_events ({columns}) VALUES ({marks})",
        list(values.values()),
    )


@pytest.fixture
def one_event(admin_conninfo: str, seeded: None) -> None:
    """An event written by alice, inserted as the admin so it survives across connections."""
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        record(conn, USERS["alice"], task_id="ENG-482")


def test_user_can_record_an_event_as_themselves(app_conninfo: str, seeded: None) -> None:
    with as_user(app_conninfo, USERS["alice"]) as conn:
        record(conn, USERS["alice"])
        row = conn.execute("SELECT kind, actor_id FROM provenance_events").fetchone()
    assert row == ("commit", USERS["alice"])


def test_cannot_record_an_event_as_someone_else(app_conninfo: str, seeded: None) -> None:
    with (
        pytest.raises(psycopg.errors.InsufficientPrivilege),
        as_user(app_conninfo, USERS["alice"]) as conn,
    ):
        record(conn, USERS["bob"])


def test_update_is_denied(app_conninfo: str, one_event: None) -> None:
    with (
        pytest.raises(psycopg.errors.InsufficientPrivilege),
        as_user(app_conninfo, USERS["alice"]) as conn,
    ):
        conn.execute("UPDATE provenance_events SET kind = 'deployed'")


def test_delete_is_denied(app_conninfo: str, one_event: None) -> None:
    with (
        pytest.raises(psycopg.errors.InsufficientPrivilege),
        as_user(app_conninfo, USERS["alice"]) as conn,
    ):
        conn.execute("DELETE FROM provenance_events")


def test_every_signed_in_user_can_read_the_log(app_conninfo: str, one_event: None) -> None:
    for user in ("alice", "bob", "dave"):
        with as_user(app_conninfo, USERS[user]) as conn:
            rows = conn.execute("SELECT task_id FROM provenance_events").fetchall()
        assert rows == [("ENG-482",)], user


def test_no_identity_reads_nothing(app_conninfo: str, one_event: None) -> None:
    with as_user(app_conninfo, None) as conn:
        assert conn.execute("SELECT 1 FROM provenance_events").fetchall() == []


@pytest.mark.parametrize(
    "bad",
    [
        {"trace_id": "not-a-trace-id"},
        {"kind": "made_up"},
        {"head_sha": "abc123"},
    ],
    ids=["trace_id", "kind", "head_sha"],
)
def test_malformed_values_are_rejected(
    app_conninfo: str, seeded: None, bad: dict[str, object]
) -> None:
    with (
        pytest.raises(psycopg.errors.CheckViolation),
        as_user(app_conninfo, USERS["alice"]) as conn,
    ):
        record(conn, USERS["alice"], **bad)
