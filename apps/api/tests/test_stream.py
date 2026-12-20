"""The publisher: settings that make a send durable, and no silent failures.

The Kafka client is replaced by a fake that records what it was given and calls the delivery
callback the way the real one does, so these tests run without a broker.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

import pytest
from labapi.events import Heartbeat, encode, partition_key
from labapi.stream import DeliveryError, Publisher, producer_config


def beat(seq: int = 1) -> Heartbeat:
    return Heartbeat(
        event_id=uuid4(),
        trace_id="trc_demo_hb",
        tenant_id="acme",
        tag_id="pump-7",
        gateway_id="gw-1",
        sent_at=datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        seq=seq,
    )


class FakeProducer:
    def __init__(self, *, fail: Exception | None = None, deliver: bool = True) -> None:
        self.sent: list[dict[str, Any]] = []
        self.fail = fail
        self.deliver = deliver
        self.pending: list[Callable[[Exception | None, Any], None]] = []
        self.flushes: list[float] = []

    def produce(
        self,
        topic: str,
        value: bytes,
        key: bytes | None,
        on_delivery: Callable[[Exception | None, Any], None],
    ) -> None:
        self.sent.append({"topic": topic, "value": value, "key": key})
        self.pending.append(on_delivery)

    def flush(self, timeout: float) -> int:
        self.flushes.append(timeout)
        if self.deliver:
            for callback in self.pending:
                callback(self.fail, object())
            self.pending.clear()
        return len(self.pending)


def test_the_config_waits_for_every_replica_and_never_duplicates_on_retry() -> None:
    config = producer_config("127.0.0.1:47181")
    assert config["bootstrap.servers"] == "127.0.0.1:47181"
    assert config["acks"] == "all"
    assert config["enable.idempotence"] is True


def test_the_config_keeps_a_stuck_send_from_hanging_forever() -> None:
    config = producer_config("x:1")
    assert 0 < int(config["delivery.timeout.ms"]) <= 60_000


def test_publishing_sends_the_encoded_event_to_its_topic_with_its_key() -> None:
    fake = FakeProducer()
    event = beat()
    Publisher(fake).publish(event)
    assert fake.sent == [
        {"topic": "heartbeats", "value": encode(event), "key": partition_key(event)}
    ]


def test_flush_waits_for_the_broker_and_returns_how_many_were_delivered() -> None:
    fake = FakeProducer()
    publisher = Publisher(fake)
    publisher.publish(beat(1))
    publisher.publish(beat(2))
    assert publisher.flush(timeout=5) == 2
    assert fake.flushes == [5]


def test_a_failed_delivery_is_raised_not_swallowed() -> None:
    fake = FakeProducer(fail=RuntimeError("broker gone"))
    publisher = Publisher(fake)
    publisher.publish(beat())
    with pytest.raises(DeliveryError, match="broker gone"):
        publisher.flush(timeout=5)


def test_messages_that_never_got_an_answer_are_an_error_too() -> None:
    fake = FakeProducer(deliver=False)
    publisher = Publisher(fake)
    publisher.publish(beat())
    with pytest.raises(DeliveryError, match="not delivered"):
        publisher.flush(timeout=0.1)


def test_a_second_flush_starts_clean() -> None:
    fake = FakeProducer()
    publisher = Publisher(fake)
    publisher.publish(beat())
    publisher.flush(timeout=5)
    publisher.publish(beat(2))
    assert publisher.flush(timeout=5) == 1


def test_a_raw_message_goes_to_the_named_topic_unchanged_and_is_confirmed_like_any_other() -> None:
    fake = FakeProducer()
    publisher = Publisher(fake)
    publisher.publish_raw("heartbeats-dlq", key=b"k", value=b"\x00\xff odd bytes")
    assert fake.sent == [{"topic": "heartbeats-dlq", "value": b"\x00\xff odd bytes", "key": b"k"}]
    assert publisher.flush(timeout=5) == 1
