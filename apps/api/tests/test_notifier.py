"""The channel workers: one slow provider never holds up another channel.

Coat-check version: each channel is its own counter (sms, email, push) with its own queue of
people to hand a coat to. A counter works at a steady pace (rate limit), gives up on a person
who takes too long (timeout), and when a counter keeps failing it closes for a while (circuit
breaker) instead of making every person wait to find out. The other counters keep working.

The database and the providers are fakes here, so the tests run in milliseconds.
"""

import asyncio
import time
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from aiolimiter import AsyncLimiter
from labapi.notifier import (
    ChannelWorker,
    CircuitBreaker,
    Delivery,
    WorkResult,
    backoff_s,
)

NOW = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def delivery(channel: str = "email", attempts: int = 0) -> Delivery:
    return Delivery(
        alarm_id=uuid4(),
        channel=channel,
        tenant_id="acme",
        tag_id="tag-1",
        severity="critical",
        message="pressure high",
        trace_id="trc_demo_alarm",
        raised_at=NOW,
        attempts=attempts,
    )


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class FakeRepo:
    def __init__(self, due: list[Delivery]) -> None:
        self.due = list(due)
        self.claims: list[tuple[str, int, float]] = []
        self.sent: list[Delivery] = []
        self.retried: list[tuple[Delivery, str, float]] = []
        self.failed: list[tuple[Delivery, str]] = []
        self.released: list[Delivery] = []

    def claim(self, channel: str, limit: int, lease_s: float) -> list[Delivery]:
        self.claims.append((channel, limit, lease_s))
        taken, self.due = self.due[:limit], self.due[limit:]
        return taken

    def mark_sent(self, d: Delivery) -> None:
        self.sent.append(d)

    def retry(self, d: Delivery, error: str, delay_s: float) -> None:
        self.retried.append((d, error, delay_s))

    def fail(self, d: Delivery, error: str) -> None:
        self.failed.append((d, error))

    def release(self, ds: list[Delivery]) -> None:
        self.released.extend(ds)

    def expire_stale(self, channel: str, max_age_s: float) -> int:
        return 0


class OkSender:
    def __init__(self) -> None:
        self.keys: list[str] = []

    async def send(self, d: Delivery) -> None:
        self.keys.append(d.idempotency_key)


class BrokenSender:
    async def send(self, d: Delivery) -> None:
        raise RuntimeError("provider said no")


class HangingSender:
    async def send(self, d: Delivery) -> None:
        await asyncio.sleep(30)


def worker(
    repo: FakeRepo,
    sender: object,
    *,
    channel: str = "email",
    breaker: CircuitBreaker | None = None,
    timeout_s: float = 1.0,
    max_attempts: int = 3,
    limiter: AsyncLimiter | None = None,
    batch_size: int = 10,
) -> ChannelWorker:
    return ChannelWorker(
        channel,
        repo,
        sender,  # type: ignore[arg-type]
        limiter=limiter or AsyncLimiter(1000, 1),
        breaker=breaker or CircuitBreaker(failure_threshold=3, cooldown_s=30, clock=FakeClock()),
        timeout_s=timeout_s,
        max_attempts=max_attempts,
        batch_size=batch_size,
        lease_s=60,
    )


# --- backoff and the circuit breaker --------------------------------------------------------


def test_waits_between_attempts_double_and_stop_growing() -> None:
    waits = [backoff_s(n) for n in range(0, 10)]
    assert waits[:4] == [2, 4, 8, 16]
    assert max(waits) == 300
    assert waits == sorted(waits)


def test_a_new_delivery_has_a_stable_key_for_the_provider() -> None:
    d = delivery("sms")
    assert d.idempotency_key == f"{d.alarm_id}:sms"


def state_of(breaker: CircuitBreaker) -> str:
    """Read the state through a call so mypy does not assume it is unchanged since an assert."""
    return breaker.state


def test_the_breaker_stays_closed_below_the_threshold() -> None:
    breaker = CircuitBreaker(failure_threshold=3, cooldown_s=30, clock=FakeClock())
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state == "closed" and breaker.allow()


def test_the_breaker_opens_at_the_threshold_and_refuses() -> None:
    breaker = CircuitBreaker(failure_threshold=3, cooldown_s=30, clock=FakeClock())
    for _ in range(3):
        breaker.record_failure()
    assert breaker.state == "open"
    assert not breaker.allow()


def test_a_success_resets_the_count_so_failures_must_be_consecutive() -> None:
    breaker = CircuitBreaker(failure_threshold=3, cooldown_s=30, clock=FakeClock())
    breaker.record_failure()
    breaker.record_failure()
    breaker.record_success()
    breaker.record_failure()
    breaker.record_failure()
    assert breaker.state == "closed"


def test_after_the_cooldown_one_trial_is_allowed_and_success_closes_it() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker(failure_threshold=2, cooldown_s=30, clock=clock)
    breaker.record_failure()
    breaker.record_failure()
    clock.now = 29
    assert not breaker.allow()
    clock.now = 30
    assert breaker.allow() and breaker.state == "half_open"
    breaker.record_success()
    assert state_of(breaker) == "closed"


def test_a_failed_trial_opens_the_breaker_again_for_a_full_cooldown() -> None:
    clock = FakeClock()
    breaker = CircuitBreaker(failure_threshold=2, cooldown_s=30, clock=clock)
    breaker.record_failure()
    breaker.record_failure()
    clock.now = 30
    assert breaker.allow()
    breaker.record_failure()
    assert state_of(breaker) == "open"
    clock.now = 59
    assert not breaker.allow()
    clock.now = 60
    assert breaker.allow()


# --- one counter, one batch -----------------------------------------------------------------


async def test_a_batch_is_sent_and_each_delivery_marked_sent() -> None:
    items = [delivery() for _ in range(3)]
    repo, sender = FakeRepo(items), OkSender()
    result = await worker(repo, sender).run_once()
    assert result == WorkResult(sent=3, retried=0, failed=0, released=0, breaker_open=False)
    assert repo.sent == items
    assert sender.keys == [d.idempotency_key for d in items]
    assert repo.claims == [("email", 10, 60)]


async def test_a_failed_send_is_scheduled_for_a_retry_with_backoff() -> None:
    d = delivery(attempts=1)
    repo = FakeRepo([d])
    result = await worker(repo, BrokenSender()).run_once()
    assert (result.sent, result.retried, result.failed) == (0, 1, 0)
    assert repo.retried[0][0] == d
    assert "provider said no" in repo.retried[0][1]
    assert repo.retried[0][2] == backoff_s(1)


async def test_the_last_allowed_attempt_marks_the_delivery_failed_for_good() -> None:
    d = delivery(attempts=2)
    repo = FakeRepo([d])
    result = await worker(repo, BrokenSender(), max_attempts=3).run_once()
    assert (result.sent, result.retried, result.failed) == (0, 0, 1)
    assert repo.failed[0][0] == d and repo.retried == []


async def test_a_provider_that_hangs_is_cut_off_by_the_timeout() -> None:
    repo = FakeRepo([delivery()])
    started = time.monotonic()
    result = await worker(repo, HangingSender(), timeout_s=0.05).run_once()
    assert time.monotonic() - started < 2
    assert result.retried == 1
    assert "TimeoutError" in repo.retried[0][1]


async def test_once_the_breaker_opens_the_rest_of_the_batch_is_handed_back_untouched() -> None:
    items = [delivery() for _ in range(6)]
    repo = FakeRepo(items)
    breaker = CircuitBreaker(failure_threshold=3, cooldown_s=30, clock=FakeClock())
    result = await worker(repo, BrokenSender(), breaker=breaker).run_once()
    assert result.retried == 3 and result.released == 3
    assert repo.released == items[3:]
    assert breaker.state == "open"


async def test_an_open_breaker_claims_nothing_at_all() -> None:
    breaker = CircuitBreaker(failure_threshold=1, cooldown_s=30, clock=FakeClock())
    breaker.record_failure()
    repo = FakeRepo([delivery()])
    result = await worker(repo, OkSender(), breaker=breaker).run_once()
    assert result.breaker_open is True and result.sent == 0
    assert repo.claims == []


async def test_an_empty_queue_is_not_an_error() -> None:
    result = await worker(FakeRepo([]), OkSender()).run_once()
    assert result == WorkResult(sent=0, retried=0, failed=0, released=0, breaker_open=False)


async def test_every_send_waits_its_turn_at_the_rate_limiter() -> None:
    repo = FakeRepo([delivery() for _ in range(5)])
    limiter = AsyncLimiter(2, 0.2)  # two per 0.2 s, bursting the first two
    started = time.monotonic()
    await worker(repo, OkSender(), limiter=limiter).run_once()
    elapsed = time.monotonic() - started
    assert len(repo.sent) == 5
    # Two go at once, then one per 0.1 s: about 0.3 s. A little slack for float rounding.
    assert elapsed >= 0.25, "five sends at two per 0.2 s cannot finish in under 0.25 s"


async def test_a_slow_channel_does_not_hold_up_a_fast_one() -> None:
    sms_repo, email_repo = FakeRepo([delivery("sms")]), FakeRepo([delivery("email")])
    sms = worker(sms_repo, HangingSender(), channel="sms", timeout_s=0.5)
    email = worker(email_repo, OkSender(), channel="email")
    started = time.monotonic()
    email_done_at: list[float] = []

    async def run_email() -> None:
        await email.run_once()
        email_done_at.append(time.monotonic() - started)

    await asyncio.gather(sms.run_once(), run_email())
    assert email_repo.sent and sms_repo.retried
    assert email_done_at[0] < 0.2, "email finished while sms was still timing out"


async def test_the_simulated_provider_fails_when_told_to_and_not_otherwise() -> None:
    from labapi.notifier import SendError, SimulatedSender

    d = delivery("sms")
    await SimulatedSender("sms", latency_s=0, fail_rate=0.0).send(d)
    with pytest.raises(SendError, match="sms"):
        await SimulatedSender("sms", latency_s=0, fail_rate=1.0).send(d)


def test_the_requeue_command_names_a_channel_and_has_a_recipe() -> None:
    import shutil

    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    from test_k8s_wiring import recipe_lines

    lines = recipe_lines("delivery-requeue")
    assert any("labapi.notifier" in line and "--requeue" in line for line in lines)


def test_there_is_a_recipe_for_the_heartbeat_monitor() -> None:
    import shutil

    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    from test_k8s_wiring import recipe_lines

    assert any("labapi.monitor" in line for line in recipe_lines("monitor"))
