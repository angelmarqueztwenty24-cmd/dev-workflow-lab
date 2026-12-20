"""The storage consumer: store first, then move the bookmark.

Coat-check rule: a clerk moves the bookmark (the Kafka offset) only after the coat is safely
stored. If the clerk faints in between, the next clerk starts from the old bookmark and stores
the coat again, and the ticket number (`event_id`, the primary key) makes that harmless. That is
"at-least-once delivery" plus an idempotent write, which behaves like "exactly once" where it
matters.

Per batch the order is fixed: decode, dead-letter what cannot be handled (and wait for the
broker to confirm), store the rest (retrying while the database is down), and only then commit.
Cost per batch of B messages: O(B) to decode and group, one SQL statement, one commit.
"""

import argparse
import base64
import json
import signal
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, cast

import psycopg
from confluent_kafka import TopicPartition

from labapi.config import Settings
from labapi.db_admin import admin_url
from labapi.events import ALARMS_TOPIC, HEARTBEATS_TOPIC, Alarm, Heartbeat, decode


class StoreUnavailable(RuntimeError):
    """The database could not be reached or refused the write. Worth retrying."""


class BrokerError(RuntimeError):
    """Kafka reported an error instead of a message. Never skipped silently."""


class KafkaConsumerLike(Protocol):
    def consume(self, num_messages: int, timeout: float) -> list[Any]: ...

    def commit(self, *, offsets: list[Any], asynchronous: bool) -> Any: ...


class StoreLike(Protocol):
    """Writes a batch idempotently and returns how many events were new."""

    def insert(self, events: list[Any]) -> int: ...


class RawPublisher(Protocol):
    def publish_raw(self, topic: str, *, key: bytes | None, value: bytes) -> None: ...

    def flush(self, timeout: float) -> int: ...


@dataclass(frozen=True)
class BatchResult:
    stored: int
    duplicates: int
    dead_lettered: int
    messages: int


def consumer_config(bootstrap: str, group: str) -> dict[str, Any]:
    return {
        "bootstrap.servers": bootstrap,
        "group.id": group,
        # We commit by hand, after the write. Auto-commit would move the bookmark on a timer,
        # whether or not the coat was stored.
        "enable.auto.commit": False,
        # A new group reads the whole rack, not just what arrives after it joined.
        "auto.offset.reset": "earliest",
    }


class HeartbeatStore:
    """Writes heartbeats with one statement per batch. A repeated `event_id` is skipped."""

    _SQL = (
        "INSERT INTO heartbeat_events "
        "(event_id, trace_id, tenant_id, tag_id, gateway_id, seq, sent_at) "
        "SELECT * FROM unnest(%s::uuid[], %s::text[], %s::text[], %s::text[], %s::text[], "
        "%s::int[], %s::timestamptz[]) "
        "ON CONFLICT (event_id) DO NOTHING"
    )

    def __init__(self, conninfo: str) -> None:
        self._conninfo = conninfo

    def insert(self, events: list[Heartbeat]) -> int:
        """Returns how many rows were new. Raises StoreUnavailable if Postgres is unreachable."""
        if not events:
            return 0
        params = (
            [e.event_id for e in events],
            [e.trace_id for e in events],
            [e.tenant_id for e in events],
            [e.tag_id for e in events],
            [e.gateway_id for e in events],
            [e.seq for e in events],
            [e.sent_at for e in events],
        )
        try:
            with psycopg.connect(self._conninfo) as conn:
                return conn.execute(self._SQL, params).rowcount
        except psycopg.OperationalError as error:
            raise StoreUnavailable(str(error).strip().splitlines()[0]) from error


class StorageConsumer:
    def __init__(
        self,
        consumer: KafkaConsumerLike,
        store: StoreLike,
        dead_letters: RawPublisher,
        *,
        event_type: type[Heartbeat] | type[Alarm] = Heartbeat,
        batch_size: int = 100,
        poll_timeout_s: float = 1.0,
        retries: int = 8,
        backoff_s: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._consumer = consumer
        self._store = store
        self._dead = dead_letters
        self._event_type = event_type
        self._batch_size = batch_size
        self._poll_timeout_s = poll_timeout_s
        self._retries = retries
        self._backoff_s = backoff_s
        self._sleep = sleep

    def run_once(self) -> BatchResult | None:
        messages = self._consumer.consume(self._batch_size, self._poll_timeout_s)
        if not messages:
            return None
        for message in messages:
            if message.error() is not None:
                raise BrokerError(str(message.error()))

        rows: list[Any] = []
        dead = 0
        for message in messages:
            reason = None
            try:
                event = decode(message.value())
            except ValueError as error:
                reason = f"not a valid event: {str(error).splitlines()[0][:200]}"
            else:
                if isinstance(event, self._event_type):
                    rows.append(event)
                else:
                    reason = (
                        f"unexpected kind '{event.kind}' on {message.topic()}, "
                        f"expected '{self._event_type.model_fields['kind'].default}'"
                    )
            if reason is not None:
                self._dead_letter(message, reason)
                dead += 1
        if dead:
            self._dead.flush(30)  # confirmed by the broker BEFORE the bookmark moves

        stored = self._store_with_retry(rows) if rows else 0
        self._consumer.commit(offsets=_next_offsets(messages), asynchronous=False)
        return BatchResult(
            stored=stored,
            duplicates=len(rows) - stored,
            dead_lettered=dead,
            messages=len(messages),
        )

    def _store_with_retry(self, rows: list[Any]) -> int:
        for attempt in range(self._retries + 1):
            try:
                return self._store.insert(rows)
            except StoreUnavailable:
                if attempt == self._retries:
                    raise
                self._sleep(min(self._backoff_s * 2**attempt, 30.0))
        raise AssertionError("unreachable")  # pragma: no cover

    def _dead_letter(self, message: Any, reason: str) -> None:
        envelope = {
            "reason": reason,
            "topic": message.topic(),
            "partition": message.partition(),
            "offset": message.offset(),
            "value_b64": base64.b64encode(message.value() or b"").decode(),
        }
        self._dead.publish_raw(
            f"{message.topic()}-dlq", key=message.key(), value=json.dumps(envelope).encode()
        )


def _next_offsets(messages: Sequence[Any]) -> list[TopicPartition]:
    """The bookmark for each partition: one past the highest offset handled."""
    highest: dict[tuple[str, int], int] = {}
    for message in messages:
        key = (message.topic(), message.partition())
        highest[key] = max(highest.get(key, -1), message.offset())
    return [
        TopicPartition(topic, partition, offset + 1)
        for (topic, partition), offset in highest.items()
    ]


def main(argv: Sequence[str] | None = None) -> int:
    from confluent_kafka import Consumer

    from labapi.stream import make_publisher

    parser = argparse.ArgumentParser(description="Move events from Kafka into Postgres.")
    parser.add_argument("--bootstrap", default=Settings().kafka_bootstrap)
    parser.add_argument(
        "--kind",
        choices=("heartbeats", "alarms"),
        default="heartbeats",
        help="heartbeats: store them. alarms: write one pending delivery per channel.",
    )
    parser.add_argument("--group", default=None, help="default: storage, or notifier for alarms")
    parser.add_argument("--batch-size", type=int, default=100)
    args = parser.parse_args(argv)
    group = args.group or ("notifier" if args.kind == "alarms" else "storage")

    topic: str
    event_type: type[Heartbeat] | type[Alarm]
    store: StoreLike
    if args.kind == "alarms":
        from labapi.alarms import AlarmDeliveryStore

        topic, event_type, store = ALARMS_TOPIC, Alarm, AlarmDeliveryStore(admin_url())
    else:
        topic, event_type, store = HEARTBEATS_TOPIC, Heartbeat, HeartbeatStore(admin_url())

    kafka = Consumer(consumer_config(args.bootstrap, group))
    kafka.subscribe([topic])
    worker = StorageConsumer(
        # The client's `commit` is overloaded; we only use the keyword form in KafkaConsumerLike.
        cast(KafkaConsumerLike, kafka),
        store,
        make_publisher(args.bootstrap),
        event_type=event_type,
        batch_size=args.batch_size,
    )
    stopping = False

    def stop(_signum: int, _frame: object) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    print(f"consumer: {topic} group={group} bootstrap={args.bootstrap}", flush=True)
    try:
        while not stopping:
            try:
                result = worker.run_once()
            except StoreUnavailable as error:
                print(f"database still down, giving up this batch: {error}", file=sys.stderr)
                return 1
            if result is not None:
                print(
                    f"stored {result.stored}, duplicates {result.duplicates}, "
                    f"dead-lettered {result.dead_lettered} (of {result.messages})",
                    flush=True,
                )
    finally:
        kafka.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
