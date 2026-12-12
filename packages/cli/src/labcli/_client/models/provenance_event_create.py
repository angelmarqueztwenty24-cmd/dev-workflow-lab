from __future__ import annotations

from collections.abc import Mapping
from typing import Any, TypeVar, BinaryIO, TextIO, TYPE_CHECKING, Generator

from attrs import define as _attrs_define
from attrs import field as _attrs_field

from ..types import UNSET, Unset

from ..models.provenance_event_create_kind import ProvenanceEventCreateKind
from ..types import UNSET, Unset
from typing import cast

if TYPE_CHECKING:
  from ..models.provenance_event_create_payload import ProvenanceEventCreatePayload





T = TypeVar("T", bound="ProvenanceEventCreate")



@_attrs_define
class ProvenanceEventCreate:
    """ What a client may say about an event. Who recorded it is never in here.

        Attributes:
            kind (ProvenanceEventCreateKind):
            trace_id (str):
            base_sha (None | str | Unset):
            head_sha (None | str | Unset):
            payload (ProvenanceEventCreatePayload | Unset):
            task_id (None | str | Unset):
     """

    kind: ProvenanceEventCreateKind
    trace_id: str
    base_sha: None | str | Unset = UNSET
    head_sha: None | str | Unset = UNSET
    payload: ProvenanceEventCreatePayload | Unset = UNSET
    task_id: None | str | Unset = UNSET





    def to_dict(self) -> dict[str, Any]:
        from ..models.provenance_event_create_payload import ProvenanceEventCreatePayload # noqa: PLC0415
        kind = self.kind.value

        trace_id = self.trace_id

        base_sha: None | str | Unset
        if isinstance(self.base_sha, Unset):
            base_sha = UNSET
        else:
            base_sha = self.base_sha

        head_sha: None | str | Unset
        if isinstance(self.head_sha, Unset):
            head_sha = UNSET
        else:
            head_sha = self.head_sha

        payload: dict[str, Any] | Unset = UNSET
        if not isinstance(self.payload, Unset):
            payload = self.payload.to_dict()

        task_id: None | str | Unset
        if isinstance(self.task_id, Unset):
            task_id = UNSET
        else:
            task_id = self.task_id


        field_dict: dict[str, Any] = {}

        field_dict.update({
            "kind": kind,
            "trace_id": trace_id,
        })
        if base_sha is not UNSET:
            field_dict["base_sha"] = base_sha
        if head_sha is not UNSET:
            field_dict["head_sha"] = head_sha
        if payload is not UNSET:
            field_dict["payload"] = payload
        if task_id is not UNSET:
            field_dict["task_id"] = task_id

        return field_dict



    @classmethod
    def from_dict(cls: type[T], src_dict: Mapping[str, Any]) -> T:
        from ..models.provenance_event_create_payload import ProvenanceEventCreatePayload # noqa: PLC0415
        d = dict(src_dict)
        kind = ProvenanceEventCreateKind(d.pop("kind"))




        trace_id = d.pop("trace_id")

        def _parse_base_sha(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        base_sha = _parse_base_sha(d.pop("base_sha", UNSET))


        def _parse_head_sha(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        head_sha = _parse_head_sha(d.pop("head_sha", UNSET))


        _payload = d.pop("payload", UNSET)
        payload: ProvenanceEventCreatePayload | Unset
        if isinstance(_payload,  Unset):
            payload = UNSET
        else:
            payload = ProvenanceEventCreatePayload.from_dict(_payload)




        def _parse_task_id(data: object) -> None | str | Unset:
            if data is None:
                return data
            if isinstance(data, Unset):
                return data
            return cast(None | str | Unset, data)

        task_id = _parse_task_id(d.pop("task_id", UNSET))


        provenance_event_create = cls(
            kind=kind,
            trace_id=trace_id,
            base_sha=base_sha,
            head_sha=head_sha,
            payload=payload,
            task_id=task_id,
        )

        return provenance_event_create

