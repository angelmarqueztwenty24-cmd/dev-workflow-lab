"""The heartbeat monitor: silence becomes an alarm, once per outage.

A heartbeat that never arrives triggers nothing by itself, because there is no event to react
to. So the monitor asks "which tags have not been heard from since the cutoff?" and raises an
alarm for each. The alarm's id comes from the tag and the time of its LAST heartbeat, so checking
every few seconds names the same outage the same way, and a later outage (after the tag spoke
again) gets a new id. The delivery table downstream then does the rest.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from labapi.events import Alarm, Heartbeat
from labapi.monitor import HeartbeatMonitor, MonitorResult, SilentTag, silence_alarm
from labapi.stream import DeliveryError

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
LAST = NOW - timedelta(seconds=90)


def silent(tag: str = "tag-1", tenant: str = "acme", last: datetime = LAST) -> SilentTag:
    return SilentTag(tenant_id=tenant, tag_id=tag, last_seen=last)


class FakeReader:
    def __init__(self, *rounds: list[SilentTag]) -> None:
        self.rounds = list(rounds)
        self.cutoffs: list[datetime] = []

    def silent_since(self, cutoff: datetime) -> list[SilentTag]:
        self.cutoffs.append(cutoff)
        return self.rounds.pop(0) if self.rounds else []


class FakePublisher:
    def __init__(self, *, fail: bool = False) -> None:
        self.published: list[Alarm | Heartbeat] = []
        self.flushes = 0
        self.fail = fail

    def publish(self, event: Alarm | Heartbeat) -> None:
        self.published.append(event)

    def flush(self, timeout: float) -> int:
        self.flushes += 1
        if self.fail:
            raise DeliveryError("broker gone")
        return len(self.published)


def monitor(
    reader: FakeReader, publisher: FakePublisher, silence_s: float = 30
) -> HeartbeatMonitor:
    return HeartbeatMonitor(reader, publisher, silence_s=silence_s, severity="warning")


def test_the_same_outage_always_gets_the_same_alarm_id() -> None:
    a, b = silence_alarm(silent(), NOW), silence_alarm(silent(), NOW + timedelta(minutes=5))
    assert a.event_id == b.event_id
    assert isinstance(a.event_id, UUID)


def test_a_different_tag_tenant_or_last_heartbeat_is_a_different_alarm() -> None:
    base = silence_alarm(silent(), NOW).event_id
    assert silence_alarm(silent(tag="tag-2"), NOW).event_id != base
    assert silence_alarm(silent(tenant="zeta"), NOW).event_id != base
    assert silence_alarm(silent(last=LAST + timedelta(seconds=1)), NOW).event_id != base


def test_the_alarm_says_who_went_quiet_and_since_when() -> None:
    alarm = silence_alarm(silent(tag="pump-9"), NOW, severity="critical")
    assert (alarm.tenant_id, alarm.tag_id, alarm.severity) == ("acme", "pump-9", "critical")
    assert "pump-9" in alarm.message and "90" in alarm.message
    assert LAST.isoformat() in alarm.message
    assert alarm.raised_at == NOW
    assert alarm.trace_id.startswith("trc_")


def test_the_cutoff_is_now_minus_the_silence_threshold() -> None:
    reader, publisher = FakeReader([]), FakePublisher()
    monitor(reader, publisher, silence_s=45).run_once(NOW)
    assert reader.cutoffs == [NOW - timedelta(seconds=45)]


def test_every_silent_tag_gets_one_alarm_on_the_alarm_topic_path() -> None:
    reader, publisher = FakeReader([silent("tag-1"), silent("tag-2")]), FakePublisher()
    result = monitor(reader, publisher).run_once(NOW)
    assert result == MonitorResult(silent=2, raised=2, suppressed=0)
    assert [type(e) for e in publisher.published] == [Alarm, Alarm]
    assert {e.tag_id for e in publisher.published} == {"tag-1", "tag-2"}
    assert publisher.flushes == 1


def test_nothing_silent_means_nothing_published_and_no_flush() -> None:
    publisher = FakePublisher()
    result = monitor(FakeReader([]), publisher).run_once(NOW)
    assert result == MonitorResult(silent=0, raised=0, suppressed=0)
    assert publisher.published == [] and publisher.flushes == 0


def test_checking_again_during_the_same_outage_raises_nothing_new() -> None:
    reader = FakeReader([silent()], [silent()])
    publisher = FakePublisher()
    m = monitor(reader, publisher)
    m.run_once(NOW)
    second = m.run_once(NOW + timedelta(seconds=10))
    assert second == MonitorResult(silent=1, raised=0, suppressed=1)
    assert len(publisher.published) == 1


def test_a_second_outage_after_the_tag_spoke_again_raises_a_new_alarm() -> None:
    later = LAST + timedelta(minutes=10)
    reader = FakeReader([silent(last=LAST)], [silent(last=later)])
    publisher = FakePublisher()
    m = monitor(reader, publisher)
    m.run_once(NOW)
    second = m.run_once(NOW + timedelta(minutes=12))
    assert second.raised == 1
    assert len({e.event_id for e in publisher.published}) == 2


def test_if_the_broker_does_not_confirm_the_alarm_is_tried_again_next_check() -> None:
    reader = FakeReader([silent()], [silent()])
    publisher = FakePublisher(fail=True)
    m = monitor(reader, publisher)
    with pytest.raises(DeliveryError):
        m.run_once(NOW)
    publisher.fail = False
    second = m.run_once(NOW + timedelta(seconds=10))
    assert second.raised == 1


def test_a_recovered_tag_is_forgotten_so_memory_cannot_grow_without_limit() -> None:
    reader = FakeReader([silent("tag-1"), silent("tag-2")], [silent("tag-2")], [])
    m = monitor(reader, FakePublisher())
    m.run_once(NOW)
    assert m.remembered_outages == 2
    m.run_once(NOW + timedelta(seconds=10))
    assert m.remembered_outages == 1
    m.run_once(NOW + timedelta(seconds=20))
    assert m.remembered_outages == 0
