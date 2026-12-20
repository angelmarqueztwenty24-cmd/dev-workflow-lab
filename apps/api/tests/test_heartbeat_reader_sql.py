"""SQL-level proof of "which tags have gone quiet?".

The question is about each tag's NEWEST heartbeat. A tag with an old beat and a recent one is not
quiet. Tenants are separate: the same tag name in two tenants is two tags.
"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import psycopg
import pytest
from labapi.consumer import HeartbeatStore, StoreUnavailable
from labapi.events import Heartbeat
from labapi.monitor import HeartbeatReader

T0 = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)


def beat(tag: str, at: datetime, tenant: str = "acme") -> Heartbeat:
    return Heartbeat(
        event_id=uuid4(),
        trace_id="trc_demo_hb",
        tenant_id=tenant,
        tag_id=tag,
        gateway_id="gw-1",
        sent_at=at,
        seq=0,
    )


@pytest.fixture
def clean(admin_conninfo: str) -> str:
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        conn.execute("TRUNCATE heartbeat_events")
    return admin_conninfo


def test_only_tags_whose_newest_beat_is_older_than_the_cutoff_are_silent(clean: str) -> None:
    HeartbeatStore(clean).insert(
        [
            beat("old", T0),
            beat("fresh", T0 + timedelta(seconds=100)),
            beat("mixed", T0),
            beat("mixed", T0 + timedelta(seconds=100)),
        ]
    )
    got = HeartbeatReader(clean).silent_since(T0 + timedelta(seconds=50))
    assert [(s.tag_id, s.last_seen) for s in got] == [("old", T0)]


def test_the_last_seen_time_is_the_newest_beat_not_an_older_one(clean: str) -> None:
    HeartbeatStore(clean).insert([beat("t", T0), beat("t", T0 + timedelta(seconds=10))])
    got = HeartbeatReader(clean).silent_since(T0 + timedelta(seconds=60))
    assert got[0].last_seen == T0 + timedelta(seconds=10)


def test_the_same_tag_name_in_two_tenants_is_two_tags(clean: str) -> None:
    HeartbeatStore(clean).insert(
        [beat("pump", T0, "acme"), beat("pump", T0 + timedelta(seconds=100), "zeta")]
    )
    got = HeartbeatReader(clean).silent_since(T0 + timedelta(seconds=50))
    assert [(s.tenant_id, s.tag_id) for s in got] == [("acme", "pump")]


def test_a_beat_exactly_at_the_cutoff_is_not_yet_silent(clean: str) -> None:
    HeartbeatStore(clean).insert([beat("edge", T0)])
    assert HeartbeatReader(clean).silent_since(T0) == []


def test_an_empty_table_has_no_silent_tags(clean: str) -> None:
    assert HeartbeatReader(clean).silent_since(T0) == []


def test_a_database_that_is_down_is_a_store_unavailable_error() -> None:
    reader = HeartbeatReader("postgresql://x:y@127.0.0.1:1/none?connect_timeout=1")
    with pytest.raises(StoreUnavailable):
        reader.silent_since(T0)
