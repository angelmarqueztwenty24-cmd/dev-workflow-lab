"""SQL-level proof of claiming deliveries: a lease, not a lock held during the send.

A worker claims a row by moving `next_attempt_at` into the future (the lease), sends, then
records the outcome. While the lease is running no other worker can claim that row. If the
worker dies mid-send the lease runs out and the row becomes claimable again. Two workers
claiming at the same moment get different rows (FOR UPDATE SKIP LOCKED).
"""

import threading
from datetime import UTC, datetime
from uuid import UUID, uuid4

import psycopg
import pytest
from labapi.alarms import AlarmDeliveryStore
from labapi.events import Alarm
from labapi.notifier import PgDeliveryRepo

NOW = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)


def alarm(severity: str = "critical") -> Alarm:
    return Alarm.model_validate(
        {
            "event_id": uuid4(),
            "trace_id": "trc_demo_alarm",
            "tenant_id": "acme",
            "tag_id": "tag-1",
            "severity": severity,
            "message": "pressure high",
            "raised_at": NOW,
        }
    )


@pytest.fixture
def seeded_deliveries(admin_conninfo: str) -> tuple[str, list[Alarm]]:
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        conn.execute("TRUNCATE alarm_deliveries")
    alarms = [alarm("critical") for _ in range(4)]
    AlarmDeliveryStore(admin_conninfo).insert(alarms)
    return admin_conninfo, alarms


def row(conninfo: str, alarm_id: UUID, channel: str) -> tuple[str, int, str | None]:
    with psycopg.connect(conninfo) as conn:
        found = conn.execute(
            "SELECT status, attempts, last_error FROM alarm_deliveries "
            "WHERE alarm_id = %s AND channel = %s",
            (alarm_id, channel),
        ).fetchone()
    assert found is not None
    return found[0], found[1], found[2]


def test_a_claim_returns_only_the_requested_channel_up_to_the_limit(
    seeded_deliveries: tuple[str, list[Alarm]],
) -> None:
    conninfo, _ = seeded_deliveries
    got = PgDeliveryRepo(conninfo).claim("sms", 3, 60)
    assert len(got) == 3
    assert {d.channel for d in got} == {"sms"}
    assert got[0].message == "pressure high" and got[0].attempts == 0


def test_a_claimed_row_cannot_be_claimed_again_while_its_lease_runs(
    seeded_deliveries: tuple[str, list[Alarm]],
) -> None:
    conninfo, _ = seeded_deliveries
    repo = PgDeliveryRepo(conninfo)
    first = repo.claim("email", 10, 60)
    assert len(first) == 4
    assert repo.claim("email", 10, 60) == []


def test_when_the_lease_runs_out_the_row_can_be_claimed_again(
    seeded_deliveries: tuple[str, list[Alarm]],
) -> None:
    conninfo, _ = seeded_deliveries
    repo = PgDeliveryRepo(conninfo)
    assert len(repo.claim("push", 10, 0)) == 4
    assert len(repo.claim("push", 10, 0)) == 4


def test_two_workers_claiming_at_once_get_different_rows(
    seeded_deliveries: tuple[str, list[Alarm]],
) -> None:
    conninfo, _ = seeded_deliveries
    results: list[list[UUID]] = []
    barrier = threading.Barrier(2)

    def claim() -> None:
        barrier.wait()
        results.append([d.alarm_id for d in PgDeliveryRepo(conninfo).claim("sms", 2, 60)])

    threads = [threading.Thread(target=claim) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(len(r) for r in results) == [2, 2]
    assert not set(results[0]) & set(results[1])


def test_mark_sent_records_the_outcome(seeded_deliveries: tuple[str, list[Alarm]]) -> None:
    conninfo, _ = seeded_deliveries
    repo = PgDeliveryRepo(conninfo)
    d = repo.claim("sms", 1, 60)[0]
    repo.mark_sent(d)
    assert row(conninfo, d.alarm_id, "sms") == ("sent", 1, None)
    with psycopg.connect(conninfo) as conn:
        sent_at = conn.execute(
            "SELECT sent_at FROM alarm_deliveries WHERE alarm_id=%s AND channel='sms'",
            (d.alarm_id,),
        ).fetchone()
    assert sent_at is not None and sent_at[0] is not None


def test_a_sent_row_is_never_claimed_again(seeded_deliveries: tuple[str, list[Alarm]]) -> None:
    conninfo, _ = seeded_deliveries
    repo = PgDeliveryRepo(conninfo)
    for d in repo.claim("email", 10, 0):
        repo.mark_sent(d)
    assert repo.claim("email", 10, 0) == []


def test_retry_counts_the_attempt_keeps_the_error_and_waits(
    seeded_deliveries: tuple[str, list[Alarm]],
) -> None:
    conninfo, _ = seeded_deliveries
    repo = PgDeliveryRepo(conninfo)
    d = repo.claim("sms", 1, 0)[0]
    repo.retry(d, "RuntimeError: provider said no", 3600)
    assert row(conninfo, d.alarm_id, "sms") == ("pending", 1, "RuntimeError: provider said no")
    assert d.alarm_id not in [x.alarm_id for x in repo.claim("sms", 10, 0)]


def test_fail_ends_the_delivery(seeded_deliveries: tuple[str, list[Alarm]]) -> None:
    conninfo, _ = seeded_deliveries
    repo = PgDeliveryRepo(conninfo)
    d = repo.claim("sms", 1, 0)[0]
    repo.fail(d, "gave up")
    assert row(conninfo, d.alarm_id, "sms") == ("failed", 1, "gave up")
    assert d.alarm_id not in [x.alarm_id for x in repo.claim("sms", 10, 0)]


def test_release_makes_the_rows_claimable_at_once_without_counting_an_attempt(
    seeded_deliveries: tuple[str, list[Alarm]],
) -> None:
    conninfo, _ = seeded_deliveries
    repo = PgDeliveryRepo(conninfo)
    taken = repo.claim("push", 2, 3600)
    repo.release(taken)
    assert row(conninfo, taken[0].alarm_id, "push")[1] == 0
    assert {d.alarm_id for d in repo.claim("push", 10, 60)} >= {d.alarm_id for d in taken}


def test_an_outcome_cannot_overwrite_a_row_someone_else_already_finished(
    seeded_deliveries: tuple[str, list[Alarm]],
) -> None:
    conninfo, _ = seeded_deliveries
    repo = PgDeliveryRepo(conninfo)
    d = repo.claim("sms", 1, 0)[0]
    repo.mark_sent(d)
    repo.fail(d, "late loser")
    assert row(conninfo, d.alarm_id, "sms")[0] == "sent"


def test_a_worker_claims_around_rows_another_worker_has_locked(
    seeded_deliveries: tuple[str, list[Alarm]],
) -> None:
    """Deterministic version of the race: one connection holds locks open on two rows while a
    worker claims. With SKIP LOCKED the worker gets the other two at once. Without it the worker
    would wait on the locks, and here the wait is cut to one second so the test fails fast."""
    from psycopg.conninfo import make_conninfo

    conninfo, _ = seeded_deliveries
    impatient = make_conninfo(conninfo, options="-c lock_timeout=1000")
    with psycopg.connect(conninfo) as holder:
        held = holder.execute(
            "SELECT alarm_id FROM alarm_deliveries WHERE channel = 'sms' "
            "ORDER BY next_attempt_at LIMIT 2 FOR UPDATE"
        ).fetchall()
        got = PgDeliveryRepo(impatient).claim("sms", 4, 60)
    assert len(got) == 2
    assert not {d.alarm_id for d in got} & {r[0] for r in held}


def test_a_late_send_report_cannot_undo_a_failure(
    seeded_deliveries: tuple[str, list[Alarm]],
) -> None:
    conninfo, _ = seeded_deliveries
    repo = PgDeliveryRepo(conninfo)
    d = repo.claim("sms", 1, 0)[0]
    repo.fail(d, "gave up")
    repo.mark_sent(d)
    assert row(conninfo, d.alarm_id, "sms") == ("failed", 1, "gave up")


def test_a_late_retry_cannot_change_a_delivery_that_was_sent(
    seeded_deliveries: tuple[str, list[Alarm]],
) -> None:
    conninfo, _ = seeded_deliveries
    repo = PgDeliveryRepo(conninfo)
    d = repo.claim("sms", 1, 0)[0]
    repo.mark_sent(d)
    repo.retry(d, "late", 60)
    assert row(conninfo, d.alarm_id, "sms") == ("sent", 1, None)


def test_requeue_puts_failed_deliveries_of_one_channel_back_in_the_queue(
    seeded_deliveries: tuple[str, list[Alarm]],
) -> None:
    """A provider outage can use up a delivery's attempts. Once the provider is fixed, an
    operator puts that channel's failed rows back, with a fresh attempt count."""
    conninfo, _ = seeded_deliveries
    repo = PgDeliveryRepo(conninfo)
    sms = repo.claim("sms", 2, 0)
    email = repo.claim("email", 1, 0)
    for d in sms:
        repo.fail(d, "outage")
    repo.fail(email[0], "other")
    sent = repo.claim("push", 1, 0)[0]
    repo.mark_sent(sent)

    assert repo.requeue_failed("sms") == 2

    for d in sms:
        assert row(conninfo, d.alarm_id, "sms") == ("pending", 0, None)
    assert row(conninfo, email[0].alarm_id, "email")[0] == "failed"
    assert row(conninfo, sent.alarm_id, "push")[0] == "sent"
    assert {d.alarm_id for d in sms} <= {d.alarm_id for d in repo.claim("sms", 10, 60)}


def test_requeue_with_nothing_failed_changes_nothing(
    seeded_deliveries: tuple[str, list[Alarm]],
) -> None:
    conninfo, _ = seeded_deliveries
    assert PgDeliveryRepo(conninfo).requeue_failed("sms") == 0
