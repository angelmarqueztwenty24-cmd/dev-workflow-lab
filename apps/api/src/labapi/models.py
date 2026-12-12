"""Request and response shapes. These become the OpenAPI contract."""

from datetime import datetime
from typing import Any, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ErrorDetail(BaseModel):
    """Shape of every error the API raises itself (FastAPI's 422 uses its own schema)."""

    detail: str


class Health(BaseModel):
    status: Literal["ok"]


class Group(BaseModel):
    id: UUID
    name: str


class Me(BaseModel):
    user_id: UUID
    groups: list[Group]


class Document(BaseModel):
    id: UUID
    owner_id: UUID
    group_id: UUID | None
    title: str
    body: str
    created_at: datetime
    updated_at: datetime


class DocumentPage(BaseModel):
    """One page of results. next_cursor is None on the last page."""

    items: list[Document]
    next_cursor: str | None = None


class DocumentCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    body: str = ""
    group_id: UUID | None = None


class DocumentUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    body: str | None = None

    @model_validator(mode="after")
    def at_least_one_field(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("provide at least one of: title, body")
        return self


# These patterns repeat the CHECK constraints in db/migrations/0003_provenance.sql. The API
# gives a friendly 422; the database stays the final authority if the two ever disagree.
TRACE_ID_PATTERN = r"^trc_[a-z0-9_]{4,60}$"
SHA_PATTERN = r"^[0-9a-f]{40}$"

ProvenanceKind = Literal[
    "run_started", "commit", "pr_opened", "review_approved", "ci_passed", "deployed"
]


class ProvenanceEventCreate(BaseModel):
    """What a client may say about an event. Who recorded it is never in here."""

    model_config = ConfigDict(extra="forbid")

    trace_id: str = Field(pattern=TRACE_ID_PATTERN)
    kind: ProvenanceKind
    task_id: str | None = Field(default=None, min_length=1, max_length=100)
    base_sha: str | None = Field(default=None, pattern=SHA_PATTERN)
    head_sha: str | None = Field(default=None, pattern=SHA_PATTERN)
    payload: dict[str, Any] = Field(default_factory=dict)


class ProvenanceEvent(BaseModel):
    id: UUID
    trace_id: str
    task_id: str | None
    kind: ProvenanceKind
    actor_id: UUID
    base_sha: str | None
    head_sha: str | None
    payload: dict[str, Any]
    occurred_at: datetime
