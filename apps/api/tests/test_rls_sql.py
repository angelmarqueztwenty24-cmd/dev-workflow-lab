"""SQL-level proof of the row-level security policies. No API involved.

These tests connect as app_user exactly like the API does, set the caller's identity the same
way, and check what Postgres allows. If a policy is wrong, it fails here first.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

import psycopg
import pytest
from labapi.testing import DOCS, GROUPS, USERS

VISIBLE_TITLES = {
    "alice": {"Alice draft", "Eng retro", "Eng roadmap", "Sales plan"},
    "bob": {"Bob notes", "Eng retro", "Eng roadmap"},
    "carol": {"Sales plan"},
    "dave": set(),
    "erin": {"Eng retro", "Eng roadmap"},
}


@contextmanager
def as_user(app_conninfo: str, user_id: UUID | None) -> Iterator[psycopg.Connection]:
    """A connection acting as one user, inside a transaction that is always rolled back."""
    with psycopg.connect(app_conninfo) as conn, conn.transaction(force_rollback=True):
        if user_id is not None:
            conn.execute("SELECT set_config('app.user_id', %s, true)", (str(user_id),))
        yield conn


def titles(conn: psycopg.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT title FROM documents")}


@pytest.mark.usefixtures("seeded")
@pytest.mark.parametrize("user", sorted(VISIBLE_TITLES))
def test_each_user_sees_exactly_their_documents(app_conninfo: str, user: str) -> None:
    with as_user(app_conninfo, USERS[user]) as conn:
        assert titles(conn) == VISIBLE_TITLES[user]


@pytest.mark.usefixtures("seeded")
def test_no_identity_fails_closed(app_conninfo: str) -> None:
    # app.user_id was never set: app_user_id() is NULL, and NULL matches no row.
    with as_user(app_conninfo, None) as conn:
        assert titles(conn) == set()


@pytest.mark.usefixtures("seeded")
def test_identity_does_not_survive_the_transaction(app_conninfo: str) -> None:
    """The pooled-connection hazard: one connection, two transactions, two callers."""
    with psycopg.connect(app_conninfo, autocommit=False) as conn:
        with conn.transaction():
            conn.execute("SELECT set_config('app.user_id', %s, true)", (str(USERS["alice"]),))
            assert len(titles(conn)) == 4
        with conn.transaction():  # same connection, no identity set this time
            assert titles(conn) == set()


@pytest.mark.usefixtures("seeded")
def test_group_member_can_read_but_not_change(app_conninfo: str) -> None:
    roadmap = DOCS["Eng roadmap"]  # owned by alice, shared with eng
    with as_user(app_conninfo, USERS["bob"]) as conn:  # bob is in eng
        cur = conn.execute("UPDATE documents SET title = 'hijacked' WHERE id = %s", (roadmap,))
        assert cur.rowcount == 0
    with as_user(app_conninfo, USERS["alice"]) as conn:
        cur = conn.execute("UPDATE documents SET title = 'renamed' WHERE id = %s", (roadmap,))
        assert cur.rowcount == 1


@pytest.mark.usefixtures("seeded")
def test_only_owner_can_delete(app_conninfo: str) -> None:
    retro = DOCS["Eng retro"]  # owned by bob, shared with eng
    with as_user(app_conninfo, USERS["alice"]) as conn:
        assert conn.execute("DELETE FROM documents WHERE id = %s", (retro,)).rowcount == 0
    with as_user(app_conninfo, USERS["bob"]) as conn:
        assert conn.execute("DELETE FROM documents WHERE id = %s", (retro,)).rowcount == 1


@pytest.mark.usefixtures("seeded")
def test_cannot_create_a_document_owned_by_someone_else(app_conninfo: str) -> None:
    with (
        as_user(app_conninfo, USERS["bob"]) as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute(
            "INSERT INTO documents (owner_id, title) VALUES (%s, 'forged')", (USERS["alice"],)
        )


@pytest.mark.usefixtures("seeded")
def test_cannot_create_in_a_group_you_do_not_belong_to(app_conninfo: str) -> None:
    with (
        as_user(app_conninfo, USERS["carol"]) as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute(
            "INSERT INTO documents (owner_id, group_id, title) VALUES (%s, %s, 'sneaky')",
            (USERS["carol"], GROUPS["eng"]),
        )


@pytest.mark.usefixtures("seeded")
def test_cannot_move_a_document_into_a_foreign_group(app_conninfo: str) -> None:
    with (
        as_user(app_conninfo, USERS["carol"]) as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute(
            "UPDATE documents SET group_id = %s WHERE id = %s",
            (GROUPS["eng"], DOCS["Sales plan"]),
        )


@pytest.mark.usefixtures("seeded")
def test_owner_column_is_not_updatable(app_conninfo: str) -> None:
    # Blocked by the column-level GRANT, independent of any policy.
    with (
        as_user(app_conninfo, USERS["alice"]) as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute(
            "UPDATE documents SET owner_id = %s WHERE id = %s",
            (USERS["bob"], DOCS["Alice draft"]),
        )


@pytest.mark.usefixtures("seeded")
def test_app_role_cannot_read_the_user_directory(app_conninfo: str) -> None:
    with (
        as_user(app_conninfo, USERS["alice"]) as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute("SELECT * FROM users")


def test_app_role_is_not_privileged(admin_conninfo: str) -> None:
    """Guard the guard: if app_user ever gains SUPERUSER or BYPASSRLS, every test above lies."""
    with psycopg.connect(admin_conninfo) as conn:
        row = conn.execute(
            "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'app_user'"
        ).fetchone()
    assert row == (False, False)


@pytest.mark.usefixtures("seeded")
def test_viewer_cannot_create_in_the_group(app_conninfo: str) -> None:
    with (
        pytest.raises(psycopg.errors.InsufficientPrivilege),
        as_user(app_conninfo, USERS["erin"]) as conn,
    ):
        conn.execute(
            "INSERT INTO documents (owner_id, group_id, title) VALUES (%s, %s, 'sneaky')",
            (USERS["erin"], GROUPS["eng"]),
        )


@pytest.mark.usefixtures("seeded")
def test_viewer_cannot_share_an_existing_document_into_the_group(app_conninfo: str) -> None:
    with as_user(app_conninfo, USERS["erin"]) as conn:
        conn.execute(
            "INSERT INTO documents (id, owner_id, title) VALUES (gen_random_uuid(), %s, 'mine')",
            (USERS["erin"],),
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "UPDATE documents SET group_id = %s WHERE owner_id = %s",
                (GROUPS["eng"], USERS["erin"]),
            )
