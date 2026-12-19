"""The storage consumer: store first, then move the bookmark.

Coat-check rule: a clerk moves the bookmark (the Kafka offset) only after the coat is safely
stored. If the clerk faints in between, the next clerk starts from the old bookmark and stores
the coat again, and the ticket number (`event_id`) makes that second store harmless.

Kafka and Postgres are replaced by fakes that write into one shared call log, so the tests can
assert ORDER: the store happens before the commit, and a dead letter is confirmed before it too.
"""

import base64
import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import pytest
from labapi.consumer import (
    BatchResult,
    BrokerError,
    StorageConsumer,
    StoreUnavailable,
    consumer_config,
)
from labapi.events import Alarm, Heartbeat, encode

NOW = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)


def beat(seq: int = 0, *, tag: str = "tag-1", event_id: UUID | None = None) -> Heartbeat:
    return Heartbeat(
        event_id=event_id or uuid4(),
        trace_id="trc_demo_hb",
        tenant_id="acme",
        tag_id=tag,
        gateway_id="gw-1",
        sent_at=NOW,
        seq=seq,
    )


class Msg:
    def __init__(
        self, value: bytes, *, partition: int = 0, offset: int = 0, topic: str = "heartbeats"
    ) -> None:
        self._value, self._partition, self._offset, self._topic = value, partition, offset, topic
        self.failure: object | None = None

    def topic(self) -> str:
        return self._topic

    def partition(self) -> int:
        return self._partition

    def offset(self) -> int:
        return self._offset

    def value(self) -> bytes:
        return self._value

    def key(self) -> bytes | None:
        return b"acme:tag-1"

    def error(self) -> object | None:
        return self.failure


def message(event: Heartbeat | Alarm, *, partition: int = 0, offset: int = 0) -> Msg:
    return Msg(encode(event), partition=partition, offset=offset)


class Log:
    def __init__(self) -> None:
        self.calls: list[str] = []


class FakeKafka:
    def __init__(self, log: Log, batches: list[list[Msg]]) -> None:
        self.log, self.batches = log, batches
        self.commits: list[list[tuple[str, int, int]]] = []
        self.fail_commit: Exception | None = None

    def consume(self, num_messages: int, timeout: float) -> list[Msg]:
        return self.batches.pop(0) if self.batches else []

    def commit(self, *, offsets: list[Any], asynchronous: bool) -> None:
        assert asynchronous is False, "commit must wait for the broker's answer"
        self.log.calls.append("commit")
        if self.fail_commit:
            raise self.fail_commit
        self.commits.append([(tp.topic, tp.partition, tp.offset) for tp in offsets])


class FakeStore:
    def __init__(self, log: Log, *, fail_times: int = 0) -> None:
        self.log, self.fail_times = log, fail_times
        self.calls: list[list[Heartbeat]] = []
        self.rows: dict[UUID, Heartbeat] = {}

    def insert(self, events: list[Heartbeat]) -> int:
        self.log.calls.append("store")
        self.calls.append(events)
        if self.fail_times:
            self.fail_times -= 1
            raise StoreUnavailable("database is down")
        before = len(self.rows)
        for event in events:
            self.rows.setdefault(event.event_id, event)
        return len(self.rows) - before


class FakeDeadLetters:
    def __init__(self, log: Log) -> None:
        self.log = log
        self.sent: list[tuple[str, bytes | None, dict[str, Any]]] = []

    def publish_raw(self, topic: str, *, key: bytes | None, value: bytes) -> None:
        self.log.calls.append("dlq-send")
        self.sent.append((topic, key, json.loads(value)))

    def flush(self, timeout: float) -> int:
        self.log.calls.append("dlq-flush")
        return 0


def build(
    batches: list[list[Msg]], *, fail_times: int = 0, retries: int = 3
) -> tuple[StorageConsumer, FakeKafka, FakeStore, FakeDeadLetters, list[float]]:
    log = Log()
    kafka, store, dlq = (
        FakeKafka(log, batches),
        FakeStore(log, fail_times=fail_times),
        FakeDeadLetters(log),
    )
    sleeps: list[float] = []
    consumer = StorageConsumer(
        kafka, store, dlq, batch_size=50, retries=retries, backoff_s=0.5, sleep=sleeps.append
    )
    return consumer, kafka, store, dlq, sleeps


def test_the_config_never_commits_on_its_own_and_starts_from_the_beginning() -> None:
    config = consumer_config("127.0.0.1:47181", "storage")
    assert config["bootstrap.servers"] == "127.0.0.1:47181"
    assert config["group.id"] == "storage"
    assert config["enable.auto.commit"] is False
    assert config["auto.offset.reset"] == "earliest"


def test_the_batch_is_stored_and_only_then_the_bookmark_moves() -> None:
    batch = [message(beat(i), offset=i) for i in range(3)]
    consumer, kafka, store, _, _ = build([batch])
    result = consumer.run_once()
    assert result == BatchResult(stored=3, duplicates=0, dead_lettered=0, messages=3)
    assert kafka.log.calls == ["store", "commit"]
    assert len(store.calls) == 1 and len(store.calls[0]) == 3


def test_the_bookmark_points_at_the_next_message_of_each_partition() -> None:
    batch = [
        message(beat(0), partition=0, offset=7),
        message(beat(1), partition=0, offset=8),
        message(beat(2, tag="tag-2"), partition=2, offset=3),
    ]
    consumer, kafka, _, _, _ = build([batch])
    consumer.run_once()
    assert sorted(kafka.commits[0]) == [("heartbeats", 0, 9), ("heartbeats", 2, 4)]


def test_nothing_polled_means_no_store_and_no_commit() -> None:
    consumer, kafka, store, _, _ = build([[]])
    assert consumer.run_once() is None
    assert kafka.log.calls == [] and store.calls == []


def test_if_the_database_is_down_the_bookmark_does_not_move() -> None:
    consumer, kafka, store, _, sleeps = build([[message(beat(0))]], fail_times=99, retries=2)
    with pytest.raises(StoreUnavailable):
        consumer.run_once()
    assert kafka.commits == []
    assert "commit" not in kafka.log.calls
    assert len(store.calls) == 3
    assert sleeps == [0.5, 1.0]


def test_a_database_that_comes_back_is_retried_and_then_committed_once() -> None:
    batch = [message(beat(0), offset=0), message(beat(1), offset=1)]
    consumer, kafka, store, _, sleeps = build([batch], fail_times=2)
    result = consumer.run_once()
    assert result is not None and result.stored == 2
    assert sleeps == [0.5, 1.0]
    assert kafka.log.calls == ["store", "store", "store", "commit"]
    assert len(kafka.commits) == 1
    assert len(store.rows) == 2


def test_crash_between_store_and_commit_stores_the_same_events_again_harmlessly() -> None:
    events = [beat(0), beat(1)]
    first = [message(e, offset=i) for i, e in enumerate(events)]
    again = [message(e, offset=i) for i, e in enumerate(events)]
    consumer, kafka, store, _, _ = build([first, again])
    kafka.fail_commit = RuntimeError("clerk fainted")
    with pytest.raises(RuntimeError, match="fainted"):
        consumer.run_once()
    kafka.fail_commit = None
    result = consumer.run_once()
    assert result is not None
    assert (result.stored, result.duplicates) == (0, 2)
    assert len(store.rows) == 2


def test_the_same_event_twice_in_one_batch_is_stored_once() -> None:
    event = beat(0)
    consumer, _, store, _, _ = build([[message(event, offset=0), message(event, offset=1)]])
    result = consumer.run_once()
    assert result is not None and (result.stored, result.duplicates) == (1, 1)
    assert len(store.rows) == 1


def test_a_message_that_is_not_an_event_goes_to_lost_and_found_and_the_rest_carry_on() -> None:
    good = beat(0)
    batch = [
        message(good, offset=0),
        Msg(b"not json at all", offset=1),
        message(beat(2), offset=2),
    ]
    consumer, kafka, store, dlq, _ = build([batch])
    result = consumer.run_once()
    assert result == BatchResult(stored=2, duplicates=0, dead_lettered=1, messages=3)
    topic, key, envelope = dlq.sent[0]
    assert topic == "heartbeats-dlq"
    assert key == b"acme:tag-1"
    assert envelope["topic"] == "heartbeats" and envelope["partition"] == 0
    assert envelope["offset"] == 1
    assert base64.b64decode(envelope["value_b64"]) == b"not json at all"
    assert envelope["reason"]
    assert kafka.commits == [[("heartbeats", 0, 3)]]


def test_lost_and_found_is_confirmed_by_the_broker_before_the_bookmark_moves() -> None:
    consumer, kafka, _, _, _ = build([[Msg(b"{", offset=0)]])
    consumer.run_once()
    calls = kafka.log.calls
    assert calls.index("dlq-flush") < calls.index("commit")


def test_an_alarm_on_the_heartbeat_rack_is_lost_and_found_not_stored_as_a_heartbeat() -> None:
    alarm = Alarm(
        event_id=uuid4(),
        trace_id="trc_demo_alarm",
        tenant_id="acme",
        tag_id="tag-1",
        severity="critical",
        message="pressure high",
        raised_at=NOW,
    )
    consumer, _, store, dlq, _ = build([[message(alarm, offset=0)]])
    result = consumer.run_once()
    assert result is not None and (result.stored, result.dead_lettered) == (0, 1)
    assert store.calls == []
    assert "alarm" in dlq.sent[0][2]["reason"]


def test_a_broker_error_is_raised_not_skipped() -> None:
    bad = Msg(b"", offset=0)
    bad.failure = "broker transport failure"
    consumer, kafka, _, _, _ = build([[bad]])
    with pytest.raises(BrokerError, match="broker transport failure"):
        consumer.run_once()
    assert kafka.commits == []


def test_there_are_recipes_to_run_the_consumer_and_count_what_it_stored() -> None:
    import shutil

    if shutil.which("just") is None:
        pytest.skip("just is not installed")
    from test_k8s_wiring import recipe_lines

    assert any("labapi.consumer" in line for line in recipe_lines("storage-consumer"))
    count = " ".join(recipe_lines("heartbeat-count"))
    assert "count(distinct event_id)" in count
    assert ";" not in count


# --- the same clerk, working the alarm rack ---------------------------------------------


def alarm_event(severity: str = "critical") -> Alarm:
    return Alarm(
        event_id=uuid4(),
        trace_id="trc_demo_alarm",
        tenant_id="acme",
        tag_id="tag-1",
        severity=severity,  # type: ignore[arg-type]
        message="pressure high",
        raised_at=NOW,
    )


class AlarmStore:
    def __init__(self) -> None:
        self.seen: dict[UUID, Alarm] = {}

    def insert(self, events: list[Any]) -> int:
        before = len(self.seen)
        for event in events:
            self.seen.setdefault(event.event_id, event)
        return len(self.seen) - before


def alarm_clerk(batch: list[Msg]) -> tuple[StorageConsumer, FakeKafka, AlarmStore, FakeDeadLetters]:
    log = Log()
    kafka, store, dlq = FakeKafka(log, [batch]), AlarmStore(), FakeDeadLetters(log)
    clerk = StorageConsumer(kafka, store, dlq, event_type=Alarm, sleep=lambda _s: None)
    return clerk, kafka, store, dlq


def test_a_clerk_told_to_expect_alarms_stores_alarms() -> None:
    a = alarm_event()
    batch = [Msg(encode(a), offset=0, topic="alarms")]
    clerk, kafka, store, _ = alarm_clerk(batch)
    result = clerk.run_once()
    assert result == BatchResult(stored=1, duplicates=0, dead_lettered=0, messages=1)
    assert list(store.seen) == [a.event_id]
    assert kafka.commits == [[("alarms", 0, 1)]]


def test_a_heartbeat_on_the_alarm_rack_goes_to_the_alarm_lost_and_found() -> None:
    batch = [Msg(encode(beat(0)), offset=0, topic="alarms")]
    clerk, kafka, store, dlq = alarm_clerk(batch)
    result = clerk.run_once()
    assert result is not None and (result.stored, result.dead_lettered) == (0, 1)
    assert dlq.sent[0][0] == "alarms-dlq"
    assert "heartbeat" in dlq.sent[0][2]["reason"]
    assert store.seen == {}
