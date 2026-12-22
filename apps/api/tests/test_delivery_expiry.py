"""Expiry by age: an alarm that is hours old is not worth a text message.

Coat check: a coat left at the counter for a week is not handed to the next person who asks, it
goes to the back room. During a long provider outage the old rule (give up after N tries) burned
rows in minutes and left an operator to requeue them by hand. Now the age decides: a delivery
keeps being retried until it is `max_age` old, then it is marked `expired`, visibly, instead of
sent late. A channel that is switched off does not expire anything while it is closed, and the
rows that went stale in the meantime are expired when it reopens, not sent.
"""

from datetime import timedelta
from uuid import UUID

import psycopg
import pytest
from labapi.alarms import AlarmDeliveryStore
from labapi.notifier import PgDeliveryRepo, WorkResult
from test_delivery_repo_sql import alarm, row
from test_kill_switches import FakeFlags
from test_notifier import FakeRepo, OkSender, delivery, worker

pytestmark = pytest.mark.anyio


class ExpiringRepo(FakeRepo):
    def __init__(self, due: list, expired: int = 0) -> None:  # type: ignore[type-arg]
        super().__init__(due)
        self.expired = expired
        self.expire_calls: list[tuple[str, float]] = []

    def expire_stale(self, channel: str, max_age_s: float) -> int:
        self.expire_calls.append((channel, max_age_s))
        return self.expired


async def test_a_worker_with_a_max_age_expires_before_it_claims() -> None:
    repo = ExpiringRepo([delivery("sms")], expired=2)
    w = worker(repo, OkSender(), channel="sms")
    w.max_age_s = 900
    result = await w.run_once()
    assert repo.expire_calls == [("sms", 900)]
    assert result.expired == 2 and result.sent == 1


async def test_a_worker_without_a_max_age_never_expires_anything() -> None:
    repo = ExpiringRepo([delivery("sms")])
    result = await worker(repo, OkSender(), channel="sms").run_once()
    assert repo.expire_calls == [] and result.expired == 0


async def test_a_switched_off_channel_expires_nothing_until_it_reopens() -> None:
    repo = ExpiringRepo([delivery("sms")], expired=3)
    w = worker(repo, OkSender(), channel="sms")
    w.max_age_s = 900
    w.flags = FakeFlags("channel.sms.enabled")
    assert await w.run_once() == WorkResult(0, 0, 0, 0, breaker_open=False, paused=True)
    assert repo.expire_calls == []
    w.flags = FakeFlags()
    assert (await w.run_once()).expired == 3  # the stale rows go out of the queue on reopening


def age(conninfo: str, alarm_id: UUID, channel: str, by: timedelta) -> None:
    with psycopg.connect(conninfo, autocommit=True) as conn:
        conn.execute(
            "UPDATE alarm_deliveries SET created_at = now() - make_interval(secs => %s::float8) "
            "WHERE alarm_id = %s AND channel = %s",
            (by.total_seconds(), alarm_id, channel),
        )


@pytest.fixture
def seeded(admin_conninfo: str) -> tuple[str, list]:  # type: ignore[type-arg]
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        conn.execute("TRUNCATE alarm_deliveries")
    alarms = [alarm("critical") for _ in range(3)]
    AlarmDeliveryStore(admin_conninfo).insert(alarms)
    return admin_conninfo, alarms


def test_only_old_pending_rows_of_that_channel_expire(seeded: tuple[str, list]) -> None:  # type: ignore[type-arg]
    conninfo, (old, fresh, sent) = seeded
    repo = PgDeliveryRepo(conninfo)
    age(conninfo, old.event_id, "sms", timedelta(minutes=20))
    age(conninfo, old.event_id, "email", timedelta(minutes=20))
    age(conninfo, sent.event_id, "sms", timedelta(minutes=20))
    [claimed] = [d for d in repo.claim("sms", 10, 60) if d.alarm_id == sent.event_id]
    repo.mark_sent(claimed)

    assert repo.expire_stale("sms", 900) == 1

    status, _, error = row(conninfo, old.event_id, "sms")
    assert status == "expired" and error is not None and "900" in error
    assert row(conninfo, old.event_id, "email")[0] == "pending"  # other channel untouched
    assert row(conninfo, fresh.event_id, "sms")[0] == "pending"  # young enough
    assert row(conninfo, sent.event_id, "sms")[0] == "sent"  # delivered rows are history


def test_expiring_twice_is_a_no_op(seeded: tuple[str, list]) -> None:  # type: ignore[type-arg]
    conninfo, (old, *_rest) = seeded
    age(conninfo, old.event_id, "sms", timedelta(hours=2))
    repo = PgDeliveryRepo(conninfo)
    assert repo.expire_stale("sms", 900) == 1
    assert repo.expire_stale("sms", 900) == 0


def test_an_expired_row_is_never_claimed(seeded: tuple[str, list]) -> None:  # type: ignore[type-arg]
    conninfo, (old, *_rest) = seeded
    age(conninfo, old.event_id, "sms", timedelta(hours=2))
    repo = PgDeliveryRepo(conninfo)
    repo.expire_stale("sms", 900)
    assert old.event_id not in {d.alarm_id for d in repo.claim("sms", 10, 60)}
