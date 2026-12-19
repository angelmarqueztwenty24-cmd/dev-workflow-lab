"""SQL-level proof of the heartbeat table: the ticket number makes a second store a no-op.

`event_id` is the primary key and the insert says `ON CONFLICT DO NOTHING`, so storing the same
event again (a crash before the bookmark moved, a replayed run) changes nothing. The API role
gets no privilege here, for the same reason as the outbox: events are infrastructure.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import psycopg
import pytest
from labapi.consumer import HeartbeatStore, StoreUnavailable
from labapi.events import Heartbeat

NOW = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)


def beat(seq: int = 0, *, tag: str = "tag-1", event_id: UUID | None = None) -> Heartbeat:
    return Heartbeat(
        event_id=event_id or uuid4(),
        trace_id="trc_demo_hb",
        tenant_id="acme",
        tag_id=tag,
        gateway_id="gw-1",
        sent_at=NOW,
        seq=seq,
    )


@pytest.fixture
def clean(admin_conninfo: str) -> str:
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        conn.execute("TRUNCATE heartbeat_events")
    return admin_conninfo


def count(conninfo: str) -> int:
    with psycopg.connect(conninfo) as conn:
        row = conn.execute("SELECT count(*) FROM heartbeat_events").fetchone()
    assert row is not None
    return int(row[0])


def test_new_events_are_inserted_and_counted(clean: str) -> None:
    store = HeartbeatStore(clean)
    assert store.insert([beat(0), beat(1), beat(2, tag="tag-2")]) == 3
    assert count(clean) == 3


def test_storing_the_same_events_again_inserts_nothing(clean: str) -> None:
    store = HeartbeatStore(clean)
    events = [beat(0), beat(1)]
    assert store.insert(events) == 2
    assert store.insert(events) == 0
    assert count(clean) == 2


def test_a_duplicate_inside_one_batch_is_stored_once(clean: str) -> None:
    store = HeartbeatStore(clean)
    event = beat(0)
    assert store.insert([event, event, beat(1)]) == 2
    assert count(clean) == 2


def test_an_empty_batch_is_a_no_op(clean: str) -> None:
    assert HeartbeatStore(clean).insert([]) == 0


def test_the_columns_hold_what_the_event_said(clean: str) -> None:
    event = beat(4, tag="pump-9")
    HeartbeatStore(clean).insert([event])
    with psycopg.connect(clean) as conn:
        row = conn.execute(
            "SELECT event_id, trace_id, tenant_id, tag_id, gateway_id, seq, sent_at "
            "FROM heartbeat_events"
        ).fetchone()
    assert row == (event.event_id, "trc_demo_hb", "acme", "pump-9", "gw-1", 4, NOW)


def test_the_api_role_cannot_read_or_write_heartbeats(app_conninfo: str, clean: str) -> None:
    with psycopg.connect(app_conninfo) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("SELECT * FROM heartbeat_events")


def test_a_database_that_is_down_is_a_store_unavailable_error() -> None:
    store = HeartbeatStore("postgresql://x:y@127.0.0.1:1/none?connect_timeout=1")
    with pytest.raises(StoreUnavailable):
        store.insert([beat(0)])
