"""The event model: what goes on the racks, and how it is keyed.

Every message carries an `event_id` (so a consumer can store it twice without harm) and a
`trace_id` (so one thing can be followed across services). The partition key is the tenant and
the tag, so one tag's events stay in order while different tags spread across partitions.
"""

import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from labapi.events import (
    Alarm,
    Heartbeat,
    decode,
    encode,
    new_trace_id,
    partition_key,
    topic_for,
)
from pydantic import ValidationError

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def heartbeat(**over: object) -> Heartbeat:
    base: dict[str, object] = {
        "event_id": uuid4(),
        "trace_id": "trc_demo_hb",
        "tenant_id": "acme",
        "tag_id": "pump-7",
        "gateway_id": "gw-1",
        "sent_at": NOW,
        "seq": 1,
    }
    return Heartbeat.model_validate(base | over)


def alarm(**over: object) -> Alarm:
    base: dict[str, object] = {
        "event_id": uuid4(),
        "trace_id": "trc_demo_alarm",
        "tenant_id": "acme",
        "tag_id": "pump-7",
        "severity": "critical",
        "message": "pressure high",
        "raised_at": NOW,
    }
    return Alarm.model_validate(base | over)


def test_the_partition_key_is_tenant_and_tag() -> None:
    assert partition_key(heartbeat()) == b"acme:pump-7"
    assert partition_key(alarm(tag_id="valve-2")) == b"acme:valve-2"


def test_two_tenants_with_the_same_tag_name_do_not_share_a_key() -> None:
    assert partition_key(heartbeat(tenant_id="acme")) != partition_key(heartbeat(tenant_id="zeta"))


def test_each_kind_goes_to_its_own_topic() -> None:
    assert topic_for(heartbeat()) == "heartbeats"
    assert topic_for(alarm()) == "alarms"


def test_encoding_round_trips_and_is_plain_json() -> None:
    original = heartbeat()
    raw = encode(original)
    assert json.loads(raw)["tag_id"] == "pump-7"
    assert decode(raw) == original
    original_alarm = alarm()
    assert decode(encode(original_alarm)) == original_alarm


def test_the_kind_travels_in_the_message_so_a_consumer_can_tell_them_apart() -> None:
    assert json.loads(encode(heartbeat()))["kind"] == "heartbeat"
    assert json.loads(encode(alarm()))["kind"] == "alarm"


def test_a_message_of_unknown_kind_is_rejected() -> None:
    with pytest.raises(ValueError):
        decode(b'{"kind": "mystery"}')


def test_garbage_is_rejected_not_guessed_at() -> None:
    with pytest.raises(ValueError):
        decode(b"not json")


def test_a_time_without_a_zone_is_rejected() -> None:
    with pytest.raises(ValidationError):
        heartbeat(sent_at=datetime(2026, 12, 18, 12, 0))


def test_ids_that_could_break_the_key_are_rejected() -> None:
    for bad in ("", "a:b", "x" * 65, "has space"):
        with pytest.raises(ValidationError):
            heartbeat(tag_id=bad)
        with pytest.raises(ValidationError):
            heartbeat(tenant_id=bad)


def test_the_trace_id_has_the_same_shape_as_the_provenance_trace_id() -> None:
    with pytest.raises(ValidationError):
        heartbeat(trace_id="nope")
    assert new_trace_id().startswith("trc_")
    heartbeat(trace_id=new_trace_id())


def test_new_trace_ids_are_different() -> None:
    assert len({new_trace_id() for _ in range(50)}) == 50


def test_the_sequence_number_cannot_go_negative() -> None:
    with pytest.raises(ValidationError):
        heartbeat(seq=-1)


def test_an_alarm_severity_must_be_known() -> None:
    with pytest.raises(ValidationError):
        alarm(severity="meh")


def test_the_event_id_is_a_uuid() -> None:
    assert isinstance(heartbeat().event_id, UUID)
