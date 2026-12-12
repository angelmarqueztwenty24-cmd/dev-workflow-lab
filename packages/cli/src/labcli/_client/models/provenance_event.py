from __future__ import annotations

from collections.abc import Mapping
from typing import Any, TypeVar, BinaryIO, TextIO, TYPE_CHECKING, Generator

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..types import UNSET, Unset

from ..models.provenance_event_kind import ProvenanceEventKind
from typing import cast
from uuid import UUID
import datetime

if TYPE_CHECKING:
  from ..models.provenance_event_payload import ProvenanceEventPayload





T = TypeVar("T", bound="ProvenanceEvent")



@_attrs_define
class ProvenanceEvent:
    """ 
        Attributes:
            actor_id (UUID):
            base_sha (None | str):
            head_sha (None | str):
            id (UUID):
            kind (ProvenanceEventKind):
            occurred_at (datetime.datetime):
            payload (ProvenanceEventPayload):
            task_id (None | str):
            trace_id (str):
     """

    actor_id: UUID
    base_sha: None | str
    head_sha: None | str
    id: UUID
    kind: ProvenanceEventKind
    occurred_at: datetime.datetime
    payload: ProvenanceEventPayload
    task_id: None | str
    trace_id: str
    additional_properties: dict[str, Any] = _attrs_field(init=False, factory=dict)





    def to_dict(self) -> dict[str, Any]:
        from ..models.provenance_event_payload import ProvenanceEventPayload # noqa: PLC0415
        actor_id = str(self.actor_id)

        base_sha: None | str
        base_sha = self.base_sha

        head_sha: None | str
        head_sha = self.head_sha

        id = str(self.id)

        kind = self.kind.value

        occurred_at = self.occurred_at.isoformat()

        payload = self.payload.to_dict()

        task_id: None | str
        task_id = self.task_id

        trace_id = self.trace_id


        field_dict: dict[str, Any] = {}
        field_dict.update(self.additional_properties)
        field_dict.update({
            "actor_id": actor_id,
            "base_sha": base_sha,
            "head_sha": head_sha,
            "id": id,
            "kind": kind,
            "occurred_at": occurred_at,
            "payload": payload,
            "task_id": task_id,
            "trace_id": trace_id,
        })

        return field_dict



    @classmethod
    def from_dict(cls: type[T], src_dict: Mapping[str, Any]) -> T:
        from ..models.provenance_event_payload import ProvenanceEventPayload # noqa: PLC0415
        d = dict(src_dict)
        actor_id = UUID(d.pop("actor_id"))




        def _parse_base_sha(data: object) -> None | str:
            if data is None:
                return data
            return cast(None | str, data)

        base_sha = _parse_base_sha(d.pop("base_sha"))


        def _parse_head_sha(data: object) -> None | str:
            if data is None:
                return data
            return cast(None | str, data)

        head_sha = _parse_head_sha(d.pop("head_sha"))


        id = UUID(d.pop("id"))




        kind = ProvenanceEventKind(d.pop("kind"))




        occurred_at = datetime.datetime.fromisoformat(d.pop("occurred_at"))




        payload = ProvenanceEventPayload.from_dict(d.pop("payload"))




        def _parse_task_id(data: object) -> None | str:
            if data is None:
                return data
            return cast(None | str, data)

        task_id = _parse_task_id(d.pop("task_id"))


        trace_id = d.pop("trace_id")

        provenance_event = cls(
            actor_id=actor_id,
            base_sha=base_sha,
            head_sha=head_sha,
            id=id,
            kind=kind,
            occurred_at=occurred_at,
            payload=payload,
            task_id=task_id,
            trace_id=trace_id,
        )


        provenance_event.additional_properties = d
        return provenance_event

    @property
    def additional_keys(self) -> list[str]:
        return list(self.additional_properties.keys())

    def __getitem__(self, key: str) -> Any:
        return self.additional_properties[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self.additional_properties[key] = value

    def __delitem__(self, key: str) -> None:
        del self.additional_properties[key]

    def __contains__(self, key: str) -> bool:
        return key in self.additional_properties
