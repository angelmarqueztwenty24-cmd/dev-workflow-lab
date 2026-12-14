"""The sync worker: moves events from the Postgres outbox into the warehouse.

Needs a real Postgres, because the behaviour under test is Postgres row locking and
transaction visibility (FOR UPDATE SKIP LOCKED, commit order). The warehouse side is in memory.
"""

from collections.abc import Sequence
from uuid import UUID

import psycopg
import pytest
from labapi.testing import GROUPS, USERS
from labwh.sync import claim_batch, sync_all, sync_once
from labwh.warehouse import Event, Warehouse


def doc_id(n: int) -> UUID:
    return UUID(f"d0c00000-0000-4000-8000-0000000001{n:02d}")


def add_doc(conn: psycopg.Connection, n: int) -> None:
    conn.execute(
        "INSERT INTO documents (id, owner_id, group_id, title, body) VALUES (%s, %s, %s, 'T', 'B')",
        (doc_id(n), USERS["alice"], GROUPS["eng"]),
    )


def unpublished(conn: psycopg.Connection) -> int:
    row = conn.execute("SELECT count(*) FROM outbox_events WHERE published_at IS NULL").fetchone()
    assert row is not None
    return int(row[0])


class BrokenWarehouse:
    """A destination that is down."""

    def apply(self, events: Sequence[Event]) -> None:
        raise ConnectionError("warehouse unavailable")


def test_sync_delivers_events_and_marks_them_published(admin_conninfo: str, seeded: None) -> None:
    wh = Warehouse.open(":memory:")
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        for n in (1, 2, 3):
            add_doc(conn, n)
        assert sync_once(admin_conninfo, wh) == 3
        assert unpublished(conn) == 0
    assert all(wh.document(doc_id(n)) is not None for n in (1, 2, 3))


def test_sync_with_nothing_to_do_returns_zero(admin_conninfo: str, seeded: None) -> None:
    assert sync_once(admin_conninfo, Warehouse.open(":memory:")) == 0


def test_batch_size_limits_a_run_and_takes_the_oldest_first(
    admin_conninfo: str, seeded: None
) -> None:
    wh = Warehouse.open(":memory:")
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        for n in range(1, 6):
            add_doc(conn, n)
        assert sync_once(admin_conninfo, wh, batch_size=2) == 2
        assert unpublished(conn) == 3
    assert wh.document(doc_id(1)) is not None
    assert wh.document(doc_id(2)) is not None
    assert wh.document(doc_id(3)) is None


def test_sync_all_drains_the_outbox_in_batches(admin_conninfo: str, seeded: None) -> None:
    wh = Warehouse.open(":memory:")
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        for n in range(1, 6):
            add_doc(conn, n)
        assert sync_all(admin_conninfo, wh, batch_size=2) == 5
        assert unpublished(conn) == 0


def test_a_failing_warehouse_loses_nothing(admin_conninfo: str, seeded: None) -> None:
    """Events stay unpublished when delivery fails, so the next run retries them."""
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        add_doc(conn, 1)
        with pytest.raises(ConnectionError):
            sync_once(admin_conninfo, BrokenWarehouse())
        assert unpublished(conn) == 1
        wh = Warehouse.open(":memory:")
        assert sync_once(admin_conninfo, wh) == 1
    assert wh.document(doc_id(1)) is not None


def test_redelivery_after_a_crash_is_harmless(admin_conninfo: str, seeded: None) -> None:
    """Crash window: the warehouse took the events but the outbox was not marked yet."""
    wh = Warehouse.open(":memory:")
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        add_doc(conn, 1)
        with psycopg.connect(admin_conninfo) as claimer:
            wh.apply(claim_batch(claimer, 10))  # delivered, then the process "dies"
        before = wh.document(doc_id(1))
        assert unpublished(conn) == 1
        assert sync_once(admin_conninfo, wh) == 1  # delivered a second time
    assert wh.document(doc_id(1)) == before
    assert wh.event_count() == 1


def test_two_workers_never_claim_the_same_event(admin_conninfo: str, seeded: None) -> None:
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        for n in range(1, 5):
            add_doc(conn, n)
    with psycopg.connect(admin_conninfo) as a, psycopg.connect(admin_conninfo) as b:
        first = claim_batch(a, 2)
        second = claim_batch(b, 2)  # a still holds its locks; b skips them instead of waiting
        assert {e.id for e in first}.isdisjoint({e.id for e in second})
        assert len(first) == len(second) == 2


def test_an_event_that_commits_late_is_not_skipped(admin_conninfo: str, seeded: None) -> None:
    """The ordering trap from ADR 0005, with a real Postgres.

    Transaction A takes the lower event id but commits last. A poller that remembered
    "last id seen" would move past it for good. This one just claims it on the next run.
    """
    wh = Warehouse.open(":memory:")
    with psycopg.connect(admin_conninfo) as slow, psycopg.connect(admin_conninfo) as fast:
        add_doc(slow, 1)  # gets the lower event id, not committed yet
        add_doc(fast, 2)
        fast.commit()
        assert sync_once(admin_conninfo, wh) == 1  # only doc 2 is visible
        assert wh.document(doc_id(2)) is not None
        assert wh.document(doc_id(1)) is None
        slow.commit()
        assert sync_once(admin_conninfo, wh) == 1  # doc 1 arrives late, not lost
    assert wh.document(doc_id(1)) is not None


def test_claims_follow_event_id_not_physical_row_order(admin_conninfo: str, seeded: None) -> None:
    """Without ORDER BY, Postgres returns rows in whatever order it finds them."""
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        for event_id in (30, 10, 20):  # stored in this physical order
            conn.execute(
                "INSERT INTO outbox_events (id, event_type, aggregate_id, payload) "
                "VALUES (%s, 'document.created', gen_random_uuid(), '{}')",
                (event_id,),
            )
    with psycopg.connect(admin_conninfo) as conn:
        assert [e.id for e in claim_batch(conn, 2)] == [10, 20]
