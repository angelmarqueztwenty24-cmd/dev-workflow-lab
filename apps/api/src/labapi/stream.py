"""Publishing events to Kafka without losing track of them.

`produce` only queues a message; the broker's answer arrives later, in a callback. A sender
that ignores the callback can believe a message was stored when it was not. `Publisher` keeps
the answers and raises on `flush` if any message failed or never got one.
"""

from collections.abc import Callable
from typing import Any, Protocol

from labapi.events import Alarm, Heartbeat, encode, partition_key, topic_for


class DeliveryError(RuntimeError):
    pass


class ProducerLike(Protocol):
    def produce(
        self,
        topic: str,
        *,
        value: bytes,
        key: bytes | None,
        on_delivery: Callable[[Any, Any], None],
    ) -> None: ...

    def flush(self, timeout: float) -> int: ...


def producer_config(bootstrap: str) -> dict[str, Any]:
    return {
        "bootstrap.servers": bootstrap,
        # Wait for every in-sync replica, and let the broker drop a retried duplicate.
        "acks": "all",
        "enable.idempotence": True,
        # Give up on a message after 30 s instead of retrying forever.
        "delivery.timeout.ms": 30_000,
        "linger.ms": 5,
        "compression.type": "lz4",
    }


class Publisher:
    def __init__(self, producer: ProducerLike) -> None:
        self._producer = producer
        self._delivered = 0
        self._errors: list[str] = []

    def publish(self, event: Heartbeat | Alarm) -> None:
        self._producer.produce(
            topic_for(event),
            value=encode(event),
            key=partition_key(event),
            on_delivery=self._on_delivery,
        )

    def publish_raw(self, topic: str, *, key: bytes | None, value: bytes) -> None:
        """Send bytes as they are (used for dead letters, which may not be valid events)."""
        self._producer.produce(topic, value=value, key=key, on_delivery=self._on_delivery)

    def flush(self, timeout: float) -> int:
        """Wait for the broker's answers. Returns how many were delivered, or raises."""
        unanswered = self._producer.flush(timeout)
        delivered, errors = self._delivered, self._errors
        self._delivered, self._errors = 0, []
        if errors:
            raise DeliveryError(f"{len(errors)} message(s) failed: {errors[0]}")
        if unanswered:
            raise DeliveryError(f"{unanswered} message(s) not delivered within {timeout} s")
        return delivered

    def _on_delivery(self, error: Any, _message: Any) -> None:
        if error is None:
            self._delivered += 1
        else:
            self._errors.append(str(error))


def make_publisher(bootstrap: str) -> Publisher:
    from confluent_kafka import Producer  # imported here so tests never need a broker

    return Publisher(Producer(producer_config(bootstrap)))
