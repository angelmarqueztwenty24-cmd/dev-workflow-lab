"""Alarms become pending deliveries, one row per channel, and a replay adds nothing.

Coat-check version: an alarm is a coat that must be handed to up to three people (sms, email,
push). The delivery table is the list of "who still needs to be handed it". Its key is
(alarm_id, channel), so writing the list twice for the same alarm leaves one line per person.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import psycopg
import pytest
from labapi.alarms import CHANNELS, AlarmDeliveryStore, channels_for
from labapi.consumer import StoreUnavailable
from labapi.events import Alarm

NOW = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)


def alarm(severity: str = "critical", *, event_id: UUID | None = None, tag: str = "tag-1") -> Alarm:
    return Alarm.model_validate(
        {
            "event_id": event_id or uuid4(),
            "trace_id": "trc_demo_alarm",
            "tenant_id": "acme",
            "tag_id": tag,
            "severity": severity,
            "message": "pressure high",
            "raised_at": NOW,
        }
    )


@pytest.fixture
def clean(admin_conninfo: str) -> str:
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        conn.execute("TRUNCATE alarm_deliveries")
    return admin_conninfo


def rows(conninfo: str) -> list[tuple[UUID, str, str, int]]:
    with psycopg.connect(conninfo) as conn:
        found = conn.execute(
            "SELECT alarm_id, channel, status, attempts FROM alarm_deliveries ORDER BY channel"
        ).fetchall()
    return [(r[0], r[1], r[2], r[3]) for r in found]


def test_louder_alarms_reach_more_channels() -> None:
    assert channels_for("info") == ("email",)
    assert channels_for("warning") == ("email", "push")
    assert channels_for("critical") == ("sms", "email", "push")


def test_every_routed_channel_is_a_known_channel() -> None:
    for severity in ("info", "warning", "critical"):
        assert set(channels_for(severity)) <= set(CHANNELS)


def test_each_alarm_gets_one_pending_row_per_channel(clean: str) -> None:
    store = AlarmDeliveryStore(clean)
    critical, info = alarm("critical"), alarm("info")
    assert store.insert([critical, info]) == 2
    got = rows(clean)
    assert len(got) == 4
    assert {(a, c) for a, c, _, _ in got if a == critical.event_id} == {
        (critical.event_id, "sms"),
        (critical.event_id, "email"),
        (critical.event_id, "push"),
    }
    assert {(s, n) for _, _, s, n in got} == {("pending", 0)}


def test_the_same_alarm_again_adds_no_rows_and_counts_as_nothing_new(clean: str) -> None:
    store = AlarmDeliveryStore(clean)
    event = alarm("critical")
    assert store.insert([event]) == 1
    assert store.insert([event]) == 0
    assert len(rows(clean)) == 3


def test_a_duplicate_inside_one_batch_counts_once(clean: str) -> None:
    store = AlarmDeliveryStore(clean)
    event = alarm("warning")
    assert store.insert([event, event]) == 1
    assert len(rows(clean)) == 2


def test_an_empty_batch_is_a_no_op(clean: str) -> None:
    assert AlarmDeliveryStore(clean).insert([]) == 0


def test_the_message_is_kept_so_a_worker_needs_no_second_lookup(clean: str) -> None:
    event = alarm("info", tag="pump-9")
    AlarmDeliveryStore(clean).insert([event])
    with psycopg.connect(clean) as conn:
        row = conn.execute(
            "SELECT tenant_id, tag_id, severity, message, trace_id, raised_at FROM alarm_deliveries"
        ).fetchone()
    assert row == ("acme", "pump-9", "info", "pressure high", "trc_demo_alarm", NOW)


def test_a_status_outside_the_allowed_set_is_refused(clean: str) -> None:
    AlarmDeliveryStore(clean).insert([alarm("info")])
    with (
        psycopg.connect(clean, autocommit=True) as conn,
        pytest.raises(psycopg.errors.CheckViolation),
    ):
        conn.execute("UPDATE alarm_deliveries SET status = 'maybe'")


def test_the_api_role_cannot_read_or_write_deliveries(app_conninfo: str, clean: str) -> None:
    with psycopg.connect(app_conninfo) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("SELECT * FROM alarm_deliveries")


def test_a_database_that_is_down_is_a_store_unavailable_error() -> None:
    store = AlarmDeliveryStore("postgresql://x:y@127.0.0.1:1/none?connect_timeout=1")
    with pytest.raises(StoreUnavailable):
        store.insert([alarm()])
