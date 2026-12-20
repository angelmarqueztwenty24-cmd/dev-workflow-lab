"""Kill switches in the workers: off means "stop taking new work", never "lose work".

Coat check: closing the sms counter with a sign on the door. The people already in line stay in
line (their rows stay `pending`), the other counters keep serving, and when the sign comes down
the counter works through the line. Nothing is failed, dropped or retried while it is closed.
"""

from datetime import timedelta

import pytest
from labapi.monitor import HeartbeatMonitor
from labapi.notifier import WorkResult
from test_monitor import NOW, FakePublisher, FakeReader, silent
from test_notifier import FakeRepo, OkSender, delivery, worker

pytestmark = pytest.mark.anyio


class FakeFlags:
    """Stands in for labapi.flags.Flags: everything is on except the keys listed."""

    def __init__(self, *off: str) -> None:
        self.off = set(off)
        self.asked: list[str] = []

    def enabled(self, key: str) -> bool:
        self.asked.append(key)
        return key not in self.off


def switched(repo: FakeRepo, sender: object, flags: FakeFlags, channel: str = "sms"):  # type: ignore[no-untyped-def]
    w = worker(repo, sender, channel=channel)
    w.flags = flags
    return w


async def test_a_switched_off_channel_claims_and_sends_nothing() -> None:
    repo, sender = FakeRepo([delivery("sms") for _ in range(3)]), OkSender()
    result = await switched(repo, sender, FakeFlags("channel.sms.enabled")).run_once()
    assert result == WorkResult(0, 0, 0, 0, breaker_open=False, paused=True)
    assert repo.claims == [] and sender.keys == []
    assert len(repo.due) == 3, "the rows are still waiting"


async def test_the_switch_is_named_after_the_channel() -> None:
    flags = FakeFlags()
    await switched(FakeRepo([]), OkSender(), flags, channel="push").run_once()
    assert flags.asked == ["channel.push.enabled"]


async def test_switching_it_back_on_works_through_the_waiting_line() -> None:
    items = [delivery("sms") for _ in range(2)]
    repo, sender, flags = FakeRepo(items), OkSender(), FakeFlags("channel.sms.enabled")
    w = switched(repo, sender, flags)
    assert (await w.run_once()).paused
    flags.off.clear()
    result = await w.run_once()
    assert result.sent == 2 and not result.paused
    assert repo.sent == items


async def test_other_channels_keep_working_while_one_is_off() -> None:
    flags = FakeFlags("channel.sms.enabled")
    sms = switched(FakeRepo([delivery("sms")]), OkSender(), flags, "sms")
    email_repo = FakeRepo([delivery("email")])
    email = switched(email_repo, OkSender(), flags, "email")
    assert (await sms.run_once()).paused
    assert (await email.run_once()).sent == 1


async def test_a_worker_without_flags_behaves_as_before() -> None:
    repo = FakeRepo([delivery("sms")])
    result = await worker(repo, OkSender(), channel="sms").run_once()
    assert result.sent == 1 and not result.paused


def test_a_switched_off_monitor_checks_and_raises_nothing() -> None:
    reader, publisher = FakeReader([silent()]), FakePublisher()
    m = HeartbeatMonitor(
        reader,
        publisher,
        silence_s=30,
        flags=FakeFlags("monitor.enabled"),  # type: ignore[arg-type]
    )
    result = m.run_once(NOW)
    assert result.paused and (result.silent, result.raised) == (0, 0)
    assert reader.cutoffs == [] and publisher.published == []


def test_a_monitor_switched_back_on_still_raises_the_outage_it_missed() -> None:
    flags = FakeFlags("monitor.enabled")
    reader = FakeReader([silent()], [silent()])
    publisher = FakePublisher()
    m = HeartbeatMonitor(reader, publisher, silence_s=30, flags=flags)  # type: ignore[arg-type]
    assert m.run_once(NOW).paused
    flags.off.clear()
    result = m.run_once(NOW + timedelta(seconds=10))
    assert result.raised == 1 and not result.paused
