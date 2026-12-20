"""Real-broker tests: the consumer's promises, checked against an actual Kafka.

The unit tests use a fake consumer, so they prove OUR logic. These prove the parts a fake cannot:
that the bookmark really survives a restart, that an uncommitted batch really comes back, and
that a dead letter really lands in the dead-letter topic.

They are skipped unless LAB_INTEGRATION=1, so `just ci` stays hermetic. Run them with
`just test-integration` (needs `just kube-kafka-up` and `just db-up`). Every test makes its own
topic and consumer group and deletes the topic afterwards, so your real topics are never touched.
The database is the throwaway `labtest` one, never your lab database.

`LAB_KAFKA_BOOTSTRAP` points the tests at another broker (for example a Testcontainers one).
"""

import contextlib
import json
import os
import time
from collections.abc import Callable, Iterator
from typing import Any, cast
from uuid import uuid4

import psycopg
import pytest
from labapi.config import DEFAULT_KAFKA_BOOTSTRAP
from labapi.consumer import (
    BatchResult,
    HeartbeatStore,
    KafkaConsumerLike,
    StorageConsumer,
    StoreUnavailable,
    consumer_config,
)
from labapi.events import Heartbeat, encode
from labapi.stream import make_publisher

pytestmark = pytest.mark.skipif(
    os.environ.get("LAB_INTEGRATION") != "1",
    reason="real-broker tests: run with `just test-integration`",
)

WAIT_S = 30.0


def beat(seq: int) -> Heartbeat:
    return Heartbeat(
        event_id=uuid4(),
        trace_id="trc_integration",
        tenant_id="acme",
        tag_id="tag-1",
        gateway_id="gw-1",
        sent_at="2026-12-19T09:00:00Z",  # type: ignore[arg-type]
        seq=seq,
    )


@pytest.fixture(scope="module")
def bootstrap() -> str:
    return os.environ.get("LAB_KAFKA_BOOTSTRAP", DEFAULT_KAFKA_BOOTSTRAP)


@pytest.fixture
def topic(bootstrap: str) -> Iterator[str]:
    """A private topic plus its dead-letter twin. Auto-create is off on the broker, so make it."""
    from confluent_kafka.admin import AdminClient
    from confluent_kafka.cimpl import NewTopic

    name = f"it-{uuid4().hex[:12]}"
    names = [name, f"{name}-dlq"]
    admin = AdminClient({"bootstrap.servers": bootstrap})
    for future in admin.create_topics([NewTopic(n, 1, 1) for n in names]).values():
        future.result(WAIT_S)
    yield name
    for future in admin.delete_topics(names).values():
        with contextlib.suppress(Exception):  # cleanup must never hide the test's own result
            future.result(WAIT_S)


@pytest.fixture
def clean(admin_conninfo: str) -> str:
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        conn.execute("TRUNCATE heartbeat_events")
    return admin_conninfo


def stored_count(conninfo: str) -> int:
    with psycopg.connect(conninfo) as conn:
        row = conn.execute("SELECT count(*) FROM heartbeat_events").fetchone()
    assert row is not None
    return int(row[0])


def publish(bootstrap: str, topic: str, payloads: list[bytes]) -> None:
    publisher = make_publisher(bootstrap)
    for payload in payloads:
        publisher.publish_raw(topic, key=b"acme:tag-1", value=payload)
    publisher.flush(WAIT_S)


class Worker:
    """One storage clerk on a real consumer. `close()` is the clerk going home."""

    def __init__(
        self, bootstrap: str, topic: str, group: str, store: Any, *, retries: int = 0
    ) -> None:
        from confluent_kafka import Consumer

        self._kafka = Consumer(consumer_config(bootstrap, group))
        self._kafka.subscribe([topic])
        self.consumer = StorageConsumer(
            cast(KafkaConsumerLike, self._kafka),
            store,
            make_publisher(bootstrap),
            poll_timeout_s=1.0,
            retries=retries,
            sleep=lambda _s: None,
        )

    def drain(self, want: int) -> list[BatchResult]:
        """Run batches until `want` messages were handled, or give up after WAIT_S."""
        results: list[BatchResult] = []
        deadline = time.monotonic() + WAIT_S
        while sum(r.messages for r in results) < want and time.monotonic() < deadline:
            result = self.consumer.run_once()
            if result is not None:
                results.append(result)
        return results

    def quiet_for(self, seconds: float) -> bool:
        """True if nothing at all arrives for `seconds` (the bookmark is past everything)."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self.consumer.run_once() is not None:
                return False
        return True

    def close(self) -> None:
        self._kafka.close()


@pytest.fixture
def make_worker(bootstrap: str, topic: str) -> Iterator[Callable[..., Worker]]:
    workers: list[Worker] = []

    def build(group: str, store: Any, **kwargs: Any) -> Worker:
        worker = Worker(bootstrap, topic, group, store, **kwargs)
        workers.append(worker)
        return worker

    yield build
    for worker in workers:
        worker.close()


class FlakyStore:
    """Postgres that is down for the first `failures` writes, then fine."""

    def __init__(self, real: HeartbeatStore, failures: int) -> None:
        self._real = real
        self.failures = failures

    def insert(self, events: list[Any]) -> int:
        if self.failures > 0:
            self.failures -= 1
            raise StoreUnavailable("simulated outage")
        return self._real.insert(events)


def test_the_bookmark_survives_a_restart(
    bootstrap: str, topic: str, clean: str, make_worker: Callable[..., Worker]
) -> None:
    publish(bootstrap, topic, [encode(beat(i)) for i in range(5)])
    group = f"g-{uuid4().hex[:8]}"

    first = make_worker(group, HeartbeatStore(clean))
    assert sum(r.stored for r in first.drain(5)) == 5
    first.close()

    # Same group, new process: the bookmark is on the broker, so nothing is read again.
    second = make_worker(group, HeartbeatStore(clean))
    assert second.quiet_for(5.0)
    assert stored_count(clean) == 5


def test_an_uncommitted_batch_comes_back_and_is_stored_once(
    bootstrap: str, topic: str, clean: str, make_worker: Callable[..., Worker]
) -> None:
    publish(bootstrap, topic, [encode(beat(i)) for i in range(4)])
    group = f"g-{uuid4().hex[:8]}"

    crashing = make_worker(group, FlakyStore(HeartbeatStore(clean), failures=1))
    with pytest.raises(StoreUnavailable):
        crashing.drain(4)  # the write failed, so the bookmark must NOT have moved
    assert stored_count(clean) == 0
    crashing.close()

    recovered = make_worker(group, HeartbeatStore(clean))
    assert sum(r.stored for r in recovered.drain(4)) == 4
    assert stored_count(clean) == 4


def test_a_new_group_replays_everything_and_the_rows_stay_unique(
    bootstrap: str, topic: str, clean: str, make_worker: Callable[..., Worker]
) -> None:
    publish(bootstrap, topic, [encode(beat(i)) for i in range(3)])

    a = make_worker(f"g-{uuid4().hex[:8]}", HeartbeatStore(clean))
    assert sum(r.stored for r in a.drain(3)) == 3

    b = make_worker(f"g-{uuid4().hex[:8]}", HeartbeatStore(clean))
    replay = b.drain(3)
    assert sum(r.stored for r in replay) == 0
    assert sum(r.duplicates for r in replay) == 3
    assert stored_count(clean) == 3


def test_a_poison_message_lands_in_the_dead_letter_topic(
    bootstrap: str, topic: str, clean: str, make_worker: Callable[..., Worker]
) -> None:
    from confluent_kafka import Consumer

    publish(bootstrap, topic, [b"this is not json", encode(beat(1))])
    worker = make_worker(f"g-{uuid4().hex[:8]}", HeartbeatStore(clean))
    results = worker.drain(2)
    assert sum(r.stored for r in results) == 1
    assert sum(r.dead_lettered for r in results) == 1

    reader = Consumer(consumer_config(bootstrap, f"g-{uuid4().hex[:8]}"))
    reader.subscribe([f"{topic}-dlq"])
    try:
        message = None
        deadline = time.monotonic() + WAIT_S
        while message is None and time.monotonic() < deadline:
            message = reader.poll(1.0)
    finally:
        reader.close()
    assert message is not None and message.error() is None
    raw = message.value()
    assert raw is not None
    envelope = json.loads(raw)
    assert envelope["topic"] == topic
    assert envelope["reason"].startswith("not a valid event")
