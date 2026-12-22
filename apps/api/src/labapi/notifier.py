"""The channel workers: sms, email and push each get their own counter.

Each counter works at a steady pace (rate limiter), gives up on a send that takes too long
(timeout), and closes for a while when sends keep failing (circuit breaker) so it stops asking
a provider that is down. Counters are independent: a hung SMS provider never delays email.

Flow per batch: claim due rows with a lease, send each one (outside any database transaction),
then record sent, retry-later or failed. Concurrency inside one channel is 1, so the rate limit
is exact; run more channels or more processes to go wider (rows are claimed with SKIP LOCKED).

Cost per batch of B deliveries: O(B) sends, one claim statement, and B small updates.
"""

import argparse
import asyncio
import contextlib
import random
import signal
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

import psycopg
from aiolimiter import AsyncLimiter

from labapi.alarms import CHANNELS
from labapi.consumer import StoreUnavailable
from labapi.db_admin import admin_url

MAX_BACKOFF_S = 300.0


def backoff_s(attempts: int) -> float:
    """Seconds to wait after the given number of failed attempts: 2, 4, 8, ... capped at 300."""
    return float(min(2.0 * 2**attempts, MAX_BACKOFF_S))


@dataclass(frozen=True)
class Delivery:
    alarm_id: UUID
    channel: str
    tenant_id: str
    tag_id: str
    severity: str
    message: str
    trace_id: str
    raised_at: datetime
    attempts: int

    @property
    def idempotency_key(self) -> str:
        """Sent to the provider, so a provider that supports it never sends the same one twice."""
        return f"{self.alarm_id}:{self.channel}"


@dataclass(frozen=True)
class WorkResult:
    sent: int
    retried: int
    failed: int
    released: int
    breaker_open: bool
    paused: bool = False  # the channel's kill switch is off: nothing was claimed
    expired: int = 0  # deliveries that got too old to be worth sending


class FlagReader(Protocol):
    def enabled(self, key: str) -> bool: ...


class Sender(Protocol):
    async def send(self, delivery: Delivery) -> None: ...


class DeliveryRepo(Protocol):
    def claim(self, channel: str, limit: int, lease_s: float) -> list[Delivery]: ...
    def mark_sent(self, delivery: Delivery) -> None: ...
    def retry(self, delivery: Delivery, error: str, delay_s: float) -> None: ...
    def fail(self, delivery: Delivery, error: str) -> None: ...
    def release(self, deliveries: list[Delivery]) -> None: ...
    def expire_stale(self, channel: str, max_age_s: float) -> int: ...


class CircuitBreaker:
    """Closed: calls go through. Open: calls are refused until the cooldown has passed.
    Half-open: one trial call decides whether to close again or open for another cooldown."""

    def __init__(
        self,
        *,
        failure_threshold: int = 5,
        cooldown_s: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._threshold = failure_threshold
        self._cooldown = cooldown_s
        self._clock = clock
        self._failures = 0
        self._opened_at = 0.0
        self.state: Literal["closed", "open", "half_open"] = "closed"

    def allow(self) -> bool:
        if self.state == "open" and self._clock() - self._opened_at >= self._cooldown:
            self.state = "half_open"
        return self.state != "open"

    def record_success(self) -> None:
        self._failures = 0
        self.state = "closed"

    def record_failure(self) -> None:
        self._failures += 1
        if self.state == "half_open" or self._failures >= self._threshold:
            self.state = "open"
            self._opened_at = self._clock()
            self._failures = 0  # after the cooldown the trial starts from a clean count


class ChannelWorker:
    def __init__(
        self,
        channel: str,
        repo: DeliveryRepo,
        sender: Sender,
        *,
        limiter: AsyncLimiter,
        breaker: CircuitBreaker,
        timeout_s: float,
        max_attempts: int,
        batch_size: int,
        lease_s: float,
        flags: FlagReader | None = None,
        max_age_s: float | None = None,
    ) -> None:
        self.channel = channel
        self.flags = flags
        self.max_age_s = max_age_s
        self._repo = repo
        self._sender = sender
        self._limiter = limiter
        self.breaker = breaker
        self._timeout_s = timeout_s
        self._max_attempts = max_attempts
        self._batch_size = batch_size
        self._lease_s = lease_s

    async def run_once(self) -> WorkResult:
        if self.flags is not None and not self.flags.enabled(f"channel.{self.channel}.enabled"):
            # Switched off: claim nothing. Rows stay pending and due, so switching back on
            # works through the line. Nothing is failed or retried while the counter is closed.
            return WorkResult(0, 0, 0, 0, breaker_open=False, paused=True)
        expired = 0
        if self.max_age_s is not None:
            expired = await asyncio.to_thread(self._repo.expire_stale, self.channel, self.max_age_s)
        if not self.breaker.allow():
            # claim nothing: rows stay due
            return WorkResult(0, 0, 0, 0, breaker_open=True, expired=expired)
        batch = await asyncio.to_thread(
            self._repo.claim, self.channel, self._batch_size, self._lease_s
        )
        sent = retried = failed = released = 0
        for index, delivery in enumerate(batch):
            if not self.breaker.allow():
                rest = batch[index:]
                await asyncio.to_thread(self._repo.release, rest)
                released = len(rest)
                break
            try:
                async with self._limiter:
                    async with asyncio.timeout(self._timeout_s):
                        await self._sender.send(delivery)
            except Exception as error:  # a timeout is an Exception too (TimeoutError)
                self.breaker.record_failure()
                text = f"{type(error).__name__}: {error}"[:200]
                if delivery.attempts + 1 >= self._max_attempts:
                    await asyncio.to_thread(self._repo.fail, delivery, text)
                    failed += 1
                else:
                    delay = backoff_s(delivery.attempts)
                    await asyncio.to_thread(self._repo.retry, delivery, text, delay)
                    retried += 1
            else:
                self.breaker.record_success()
                await asyncio.to_thread(self._repo.mark_sent, delivery)
                sent += 1
        return WorkResult(sent, retried, failed, released, breaker_open=False, expired=expired)


class PgDeliveryRepo:
    """Claims and settles deliveries. Every call opens its own short connection."""

    _CLAIM = (
        "UPDATE alarm_deliveries SET next_attempt_at = now() + make_interval(secs => %s::float8) "
        "WHERE (alarm_id, channel) IN ("
        "  SELECT alarm_id, channel FROM alarm_deliveries "
        "  WHERE channel = %s AND status = 'pending' AND next_attempt_at <= now() "
        "  ORDER BY next_attempt_at LIMIT %s FOR UPDATE SKIP LOCKED) "
        "RETURNING alarm_id, channel, tenant_id, tag_id, severity, message, trace_id, "
        "raised_at, attempts"
    )

    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo

    def _execute(self, sql: str, params: Sequence[Any]) -> list[tuple[Any, ...]]:
        try:
            with psycopg.connect(self._conninfo) as conn:
                cursor = conn.execute(sql, params)
                return cursor.fetchall() if cursor.description else []
        except psycopg.OperationalError as error:
            raise StoreUnavailable(str(error).strip().splitlines()[0]) from error

    def claim(self, channel: str, limit: int, lease_s: float) -> list[Delivery]:
        rows = self._execute(self._CLAIM, (lease_s, channel, limit))
        return [Delivery(*row) for row in rows]

    def mark_sent(self, delivery: Delivery) -> None:
        self._execute(
            "UPDATE alarm_deliveries SET status = 'sent', sent_at = now(), "
            "attempts = attempts + 1, last_error = NULL "
            "WHERE alarm_id = %s AND channel = %s AND status = 'pending'",
            (delivery.alarm_id, delivery.channel),
        )

    def retry(self, delivery: Delivery, error: str, delay_s: float) -> None:
        self._execute(
            "UPDATE alarm_deliveries SET attempts = attempts + 1, last_error = %s, "
            "next_attempt_at = now() + make_interval(secs => %s::float8) "
            "WHERE alarm_id = %s AND channel = %s AND status = 'pending'",
            (error, delay_s, delivery.alarm_id, delivery.channel),
        )

    def fail(self, delivery: Delivery, error: str) -> None:
        self._execute(
            "UPDATE alarm_deliveries SET status = 'failed', attempts = attempts + 1, "
            "last_error = %s WHERE alarm_id = %s AND channel = %s AND status = 'pending'",
            (error, delivery.alarm_id, delivery.channel),
        )

    def requeue_failed(self, channel: str) -> int:
        """Put a channel's failed deliveries back in the queue with a fresh attempt count.
        For an operator, after the provider is fixed. Returns how many were put back."""
        rows = self._execute(
            "UPDATE alarm_deliveries SET status = 'pending', attempts = 0, last_error = NULL, "
            "next_attempt_at = now() WHERE status = 'failed' AND channel = %s RETURNING alarm_id",
            (channel,),
        )
        return len(rows)

    def expire_stale(self, channel: str, max_age_s: float) -> int:
        """Mark this channel's pending deliveries older than `max_age_s` as expired.
        Age counts from when the delivery was created, not from the last attempt."""
        rows = self._execute(
            "UPDATE alarm_deliveries SET status = 'expired', "
            "last_error = 'expired: older than ' || %s::text || ' s without being delivered' "
            "WHERE channel = %s AND status = 'pending' "
            "AND created_at < now() - make_interval(secs => %s::float8) RETURNING alarm_id",
            (int(max_age_s), channel, max_age_s),
        )
        return len(rows)

    def release(self, deliveries: list[Delivery]) -> None:
        if not deliveries:
            return
        self._execute(
            "UPDATE alarm_deliveries SET next_attempt_at = now() "
            "WHERE (alarm_id, channel) IN (SELECT * FROM unnest(%s::uuid[], %s::text[])) "
            "AND status = 'pending'",
            ([d.alarm_id for d in deliveries], [d.channel for d in deliveries]),
        )


class SendError(RuntimeError):
    pass


class SimulatedSender:
    """A stand-in provider for the lab: waits `latency_s`, fails with probability `fail_rate`.
    Seeded, so a run can be repeated. Real providers (SMS, email, push) plug in as a Sender."""

    def __init__(self, channel: str, *, latency_s: float, fail_rate: float, seed: int = 7) -> None:
        self._channel = channel
        self._latency_s = latency_s
        self._fail_rate = fail_rate
        self._rng = random.Random(seed)

    async def send(self, delivery: Delivery) -> None:
        await asyncio.sleep(self._latency_s)
        if self._rng.random() < self._fail_rate:
            raise SendError(f"simulated {self._channel} outage")


def _parse_failures(items: Sequence[str]) -> dict[str, float]:
    rates: dict[str, float] = {channel: 0.0 for channel in CHANNELS}
    for item in items:
        channel, _, rate = item.partition("=")
        if channel not in rates or not rate:
            raise SystemExit(f"--fail wants channel=rate, with channel one of {CHANNELS}: {item}")
        rates[channel] = float(rate)
    return rates


async def _run(args: argparse.Namespace) -> int:
    from labapi.flags import configure_flags

    flags = configure_flags()
    repo = PgDeliveryRepo(admin_url())
    failures = _parse_failures(args.fail)
    workers = [
        ChannelWorker(
            channel,
            repo,
            SimulatedSender(channel, latency_s=args.latency, fail_rate=failures[channel]),
            limiter=AsyncLimiter(args.rate, 1),
            breaker=CircuitBreaker(
                failure_threshold=args.breaker_threshold, cooldown_s=args.cooldown
            ),
            timeout_s=args.timeout,
            max_attempts=args.max_attempts,
            batch_size=args.batch_size,
            lease_s=60,
            flags=flags,
            max_age_s=args.max_age,
        )
        for channel in CHANNELS
    ]
    stopping = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stopping.set)
    print(f"notifier: channels={','.join(CHANNELS)} failures={failures}", flush=True)
    was_open: dict[str, bool] = {channel: False for channel in CHANNELS}
    was_paused: dict[str, bool] = {channel: False for channel in CHANNELS}
    while not stopping.is_set():
        try:
            results = await asyncio.gather(*(w.run_once() for w in workers))
        except StoreUnavailable as error:
            print(f"database unavailable: {error}", file=sys.stderr)
            return 1
        busy = False
        for worker, result in zip(workers, results, strict=True):
            if result.paused != was_paused[worker.channel]:
                was_paused[worker.channel] = result.paused
                note = (
                    f"PAUSED by flag channel.{worker.channel}.enabled"
                    if result.paused
                    else "resumed"
                )
                print(f"[{worker.channel}] {note}", flush=True)
            if result.expired:
                busy = True
                print(
                    f"[{worker.channel}] expired {result.expired} (older than "
                    f"{args.max_age:g} s, not sent late)",
                    flush=True,
                )
            if result.sent or result.retried or result.failed or result.released:
                busy = True
                print(
                    f"[{worker.channel}] sent {result.sent}, retried {result.retried}, "
                    f"failed {result.failed}, handed back {result.released}",
                    flush=True,
                )
            if result.breaker_open != was_open[worker.channel]:
                was_open[worker.channel] = result.breaker_open
                state = "OPEN, skipping" if result.breaker_open else "closed again"
                print(f"[{worker.channel}] breaker {state}", flush=True)
        if args.once:
            break
        if not busy:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(stopping.wait(), timeout=args.interval)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Send pending alarm deliveries.")
    parser.add_argument(
        "--fail",
        action="append",
        default=[],
        metavar="CHANNEL=RATE",
        help="make a simulated provider fail, e.g. sms=1.0 (repeatable)",
    )
    parser.add_argument("--latency", type=float, default=0.05, help="simulated seconds per send")
    parser.add_argument("--rate", type=float, default=5, help="sends per second, per channel")
    parser.add_argument(
        "--timeout", type=float, default=2.0, help="seconds before a send is cut off"
    )
    parser.add_argument(
        "--max-attempts",
        type=int,
        default=12,
        help="a guard against a delivery that can never work. Age, not attempts, ends an outage.",
    )
    parser.add_argument(
        "--max-age",
        type=float,
        default=900.0,
        help="seconds after which a still-pending delivery expires instead of being sent late",
    )
    parser.add_argument("--batch-size", type=int, default=10)
    parser.add_argument("--breaker-threshold", type=int, default=3)
    parser.add_argument("--cooldown", type=float, default=20.0, help="seconds a breaker stays open")
    parser.add_argument("--interval", type=float, default=1.0, help="seconds to wait when idle")
    parser.add_argument("--once", action="store_true", help="run one round and exit")
    parser.add_argument(
        "--requeue",
        choices=CHANNELS,
        metavar="CHANNEL",
        help="put this channel's failed deliveries back in the queue, then exit",
    )
    args = parser.parse_args(argv)
    if args.requeue:
        count = PgDeliveryRepo(admin_url()).requeue_failed(args.requeue)
        print(f"requeued {count} failed {args.requeue} deliveries")
        return 0
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
