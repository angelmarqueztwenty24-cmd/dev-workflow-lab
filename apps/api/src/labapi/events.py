"""What goes on the racks: heartbeats and alarms, and how they are keyed.

Every event carries an `event_id` (a consumer that stores the same event twice can recognise it
and do nothing the second time) and a `trace_id` (the same shape as provenance trace ids, so
one thing can be followed across services). The partition key is tenant + tag: Kafka keeps the
order of messages that share a key, so one tag's events stay in order while different tags
spread over the partitions.
"""

import uuid
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter

from labapi.models import TRACE_ID_PATTERN

# No ":" allowed: the key is "tenant:tag", and a colon inside an id could make two different
# pairs produce the same key.
IdText = Annotated[str, Field(pattern=r"^[A-Za-z0-9_.-]{1,64}$")]
TraceId = Annotated[str, Field(pattern=TRACE_ID_PATTERN)]

HEARTBEATS_TOPIC = "heartbeats"
ALARMS_TOPIC = "alarms"


class Heartbeat(BaseModel):
    """A gateway saying "this tag is alive". Silence for too long becomes an alarm."""

    model_config = ConfigDict(frozen=True)

    kind: Literal["heartbeat"] = "heartbeat"
    event_id: uuid.UUID
    trace_id: TraceId
    tenant_id: IdText
    tag_id: IdText
    gateway_id: IdText
    sent_at: AwareDatetime
    seq: Annotated[int, Field(ge=0)]


class Alarm(BaseModel):
    """Something a person should be told about. `event_id` doubles as the alarm id."""

    model_config = ConfigDict(frozen=True)

    kind: Literal["alarm"] = "alarm"
    event_id: uuid.UUID
    trace_id: TraceId
    tenant_id: IdText
    tag_id: IdText
    severity: Literal["info", "warning", "critical"]
    message: Annotated[str, Field(min_length=1, max_length=500)]
    raised_at: AwareDatetime


Event = Annotated[Heartbeat | Alarm, Field(discriminator="kind")]
_EVENT = TypeAdapter(Event)


def new_trace_id() -> str:
    return f"trc_{uuid.uuid4().hex[:16]}"


def partition_key(event: Heartbeat | Alarm) -> bytes:
    return f"{event.tenant_id}:{event.tag_id}".encode()


def topic_for(event: Heartbeat | Alarm) -> str:
    return HEARTBEATS_TOPIC if isinstance(event, Heartbeat) else ALARMS_TOPIC


def encode(event: Heartbeat | Alarm) -> bytes:
    return event.model_dump_json().encode()


def decode(raw: bytes) -> Heartbeat | Alarm:
    """Parse a message. Raises ValueError (pydantic's ValidationError is one) on anything else."""
    return _EVENT.validate_json(raw)
