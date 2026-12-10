"""Request and response shapes. These become the OpenAPI contract."""

from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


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
