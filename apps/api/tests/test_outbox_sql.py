"""SQL-level proof of the transactional outbox (ADR 0005).

The promise: every change to a document produces exactly one event row, written in the SAME
transaction as the change. Commit keeps both, rollback discards both. There is no moment where
the document exists and the event does not (or the reverse), whatever the API does.

The tests start from a seeded database with an EMPTY outbox (the `seeded` fixture clears it
after loading the matrix), so every count below is about the statement under test.
"""

import json
from uuid import UUID

import psycopg
import pytest
from labapi.testing import DOCS, GROUPS, USERS

NEW_DOC = UUID("d0c00000-0000-4000-8000-0000000000aa")


def events(conn: psycopg.Connection) -> list[tuple[str, UUID, dict[str, object]]]:
    rows = conn.execute(
        "SELECT event_type, aggregate_id, payload FROM outbox_events ORDER BY id"
    ).fetchall()
    return [(r[0], r[1], r[2]) for r in rows]


def insert_doc(conn: psycopg.Connection, title: str = "Q1 plan", body: str = "secret text") -> None:
    conn.execute(
        "INSERT INTO documents (id, owner_id, group_id, title, body) VALUES (%s, %s, %s, %s, %s)",
        (NEW_DOC, USERS["alice"], GROUPS["eng"], title, body),
    )


def test_insert_creates_one_created_event(admin_conninfo: str, seeded: None) -> None:
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        insert_doc(conn)
        got = events(conn)
    assert [(t, a) for t, a, _ in got] == [("document.created", NEW_DOC)]
    payload = got[0][2]
    assert payload["document_id"] == str(NEW_DOC)
    assert payload["owner_id"] == str(USERS["alice"])
    assert payload["group_id"] == str(GROUPS["eng"])


def test_update_creates_an_updated_event(admin_conninfo: str, seeded: None) -> None:
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        conn.execute("UPDATE documents SET title = 'Renamed' WHERE id = %s", (DOCS["Eng roadmap"],))
        got = events(conn)
    assert [(t, a) for t, a, _ in got] == [("document.updated", DOCS["Eng roadmap"])]


def test_delete_creates_a_deleted_event(admin_conninfo: str, seeded: None) -> None:
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        conn.execute("DELETE FROM documents WHERE id = %s", (DOCS["Bob notes"],))
        got = events(conn)
    assert [(t, a) for t, a, _ in got] == [("document.deleted", DOCS["Bob notes"])]


def test_rollback_discards_the_event_with_the_change(admin_conninfo: str, seeded: None) -> None:
    """The reason the outbox exists: no event for a change that never happened."""
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        with pytest.raises(RuntimeError), conn.transaction():
            insert_doc(conn)
            raise RuntimeError("something failed after the insert")
        assert conn.execute(
            "SELECT count(*) FROM documents WHERE id = %s", (NEW_DOC,)
        ).fetchone() == (0,)
        assert events(conn) == []


def test_payload_carries_ids_and_sizes_but_never_text(admin_conninfo: str, seeded: None) -> None:
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        insert_doc(conn, title="Confidential merger", body="the secret body text")
        payload = events(conn)[0][2]
    assert "title" not in payload
    assert "body" not in payload
    raw = json.dumps(payload)
    assert "merger" not in raw
    assert "secret" not in raw
    assert payload["title_length"] == len("Confidential merger")
    assert payload["body_length"] == len("the secret body text")


def test_event_records_who_made_the_change(
    app_conninfo: str, admin_conninfo: str, seeded: None
) -> None:
    with psycopg.connect(app_conninfo) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.user_id', %s, true)", (str(USERS["alice"]),))
        insert_doc(conn)
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        payload = events(conn)[0][2]
    assert payload["actor_id"] == str(USERS["alice"])


def test_events_come_out_in_statement_order(admin_conninfo: str, seeded: None) -> None:
    with psycopg.connect(admin_conninfo, autocommit=True) as conn, conn.transaction():
        insert_doc(conn)
        conn.execute("UPDATE documents SET body = 'v2' WHERE id = %s", (NEW_DOC,))
        conn.execute("DELETE FROM documents WHERE id = %s", (NEW_DOC,))
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        kinds = [t for t, _, _ in events(conn)]
    assert kinds == ["document.created", "document.updated", "document.deleted"]


def test_the_api_role_cannot_read_write_or_forge_events(app_conninfo: str, seeded: None) -> None:
    """Events are infrastructure. The role the API uses has no privilege on the outbox."""
    for sql in (
        "SELECT * FROM outbox_events",
        "INSERT INTO outbox_events (event_type, aggregate_id, payload) "
        "VALUES ('document.created', gen_random_uuid(), '{}')",
        "UPDATE outbox_events SET published_at = now()",
        "DELETE FROM outbox_events",
    ):
        with (
            psycopg.connect(app_conninfo) as conn,
            pytest.raises(psycopg.errors.InsufficientPrivilege),
        ):
            conn.execute(sql)
