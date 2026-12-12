"""The FastAPI application.

Notice what is missing: there is no "WHERE owner_id = ..." in any read query. The API asks
for documents; Postgres decides which ones this caller may see. Authorization is not code
the API has to remember to write on every route.
"""

import base64
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

import psycopg
from fastapi import APIRouter, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.routing import APIRoute
from psycopg import errors, sql
from psycopg.types.json import Jsonb

from .auth import build_authenticator
from .config import Settings
from .db import Conn, CurrentSession, Session, open_pool
from .models import (
    TRACE_ID_PATTERN,
    Document,
    DocumentCreate,
    DocumentPage,
    DocumentUpdate,
    ErrorDetail,
    Group,
    Health,
    Me,
    ProvenanceEvent,
    ProvenanceEventCreate,
)
from .oidc import KeyResolver

DOCUMENT_COLUMNS = "id, owner_id, group_id, title, body, created_at, updated_at"

router = APIRouter()

# Errors are part of the contract: declaring them here puts them in the OpenAPI file, so the
# generated client parses a 403 into a typed ErrorDetail instead of returning nothing.
Responses = dict[int | str, dict[str, Any]]


def _error(status_code: int, description: str) -> Responses:
    return {status_code: {"model": ErrorDetail, "description": description}}


_BAD_REQUEST = _error(400, "Malformed cursor")
_UNAUTHORIZED = _error(401, "Missing, invalid or expired bearer token")
_FORBIDDEN = _error(403, "Not allowed: visible to you, or a group you are not in")
_NOT_FOUND = _error(404, "No such document, as far as the caller can see")
_UNAVAILABLE = _error(503, "Database unavailable")


def _unknown_user() -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown user")


def _forbidden_or_missing(conn: Conn, document_id: UUID) -> HTTPException:
    """Explain a write that touched zero rows.

    RLS hides rows the caller may not read, so "does not exist" and "not yours" look the
    same to the UPDATE. Re-checking visibility lets us answer 403 (you can see it, you cannot
    change it) or 404 (as far as you can tell, it is not there) without leaking that a
    document you cannot read exists.
    """
    visible = conn.execute("SELECT 1 FROM documents WHERE id = %s", (document_id,)).fetchone()
    if visible:
        return HTTPException(
            status.HTTP_403_FORBIDDEN, "You can read this document but not change it"
        )
    return HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")


@router.get("/health", response_model=Health, tags=["system"], responses=_UNAVAILABLE)
def health(request: Request) -> Health:
    try:
        with request.app.state.pool.connection() as conn:
            conn.execute("SELECT 1")
    except psycopg.Error:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Database unavailable") from None
    return Health(status="ok")


def _cannot_write_to_group(session: Session, group_id: UUID | None) -> HTTPException:
    """Pick the right 403 message. Only runs on the error path, so the extra query is free.

    memberships is filtered by RLS to the caller's own rows, so this can only ever see the
    caller's own role, never anyone else's.
    """
    with session.transaction() as conn:
        row = conn.execute(
            "SELECT role FROM memberships WHERE group_id = %s", (group_id,)
        ).fetchone()
    if row is not None and row["role"] == "viewer":
        return HTTPException(
            status.HTTP_403_FORBIDDEN, "Your role in that group is read-only (viewer)"
        )
    return HTTPException(status.HTTP_403_FORBIDDEN, "You are not a member of that group")


@router.get("/me", response_model=Me, tags=["identity"], responses=_UNAUTHORIZED)
def me(session: CurrentSession) -> Me:
    with session.transaction() as conn:
        # memberships is filtered by RLS to the caller's own rows.
        rows = conn.execute(
            "SELECT g.id, g.name FROM memberships m JOIN groups g ON g.id = m.group_id "
            "ORDER BY g.name"
        ).fetchall()
    return Me(user_id=session.user_id, groups=[Group.model_validate(r) for r in rows])


def _encode_cursor(doc: Document) -> str:
    """An opaque token for "everything after this document". Clients must not parse it."""
    raw = f"{doc.created_at.isoformat()}|{doc.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        text = base64.urlsafe_b64decode(cursor.encode()).decode()
        created_at, doc_id = text.split("|")
        return datetime.fromisoformat(created_at), UUID(doc_id)
    except ValueError as exc:  # bad base64, bad utf-8, wrong shape, bad date and bad uuid
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Malformed cursor") from exc


@router.get(
    "/documents",
    response_model=DocumentPage,
    tags=["documents"],
    responses={**_UNAUTHORIZED, **_BAD_REQUEST},
)
def list_documents(
    session: CurrentSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    after: Annotated[str | None, Query(max_length=200)] = None,
) -> DocumentPage:
    # Keyset pagination: "give me the rows after (created_at, id) of the last row you saw".
    # Both columns sort DESC, so one row-value comparison describes "after" exactly, and id
    # breaks ties between rows created in the same instant. We ask for limit + 1 rows: the
    # extra row only tells us whether another page exists.
    cursor_at, cursor_id = _decode_cursor(after) if after else (None, None)
    with session.transaction() as conn:
        rows = conn.execute(
            f"SELECT {DOCUMENT_COLUMNS} FROM documents "
            "WHERE (%(q)s::text IS NULL OR position(lower(%(q)s) in lower(title)) > 0) "
            "AND (%(at)s::timestamptz IS NULL "
            "     OR (created_at, id) < (%(at)s::timestamptz, %(cid)s::uuid)) "
            "ORDER BY created_at DESC, id DESC LIMIT %(limit)s",
            {"q": q, "at": cursor_at, "cid": cursor_id, "limit": limit + 1},
        ).fetchall()
    docs = [Document.model_validate(r) for r in rows[:limit]]
    more = len(rows) > limit
    return DocumentPage(items=docs, next_cursor=_encode_cursor(docs[-1]) if more else None)


@router.get(
    "/documents/{document_id}",
    response_model=Document,
    tags=["documents"],
    responses={**_UNAUTHORIZED, **_NOT_FOUND},
)
def get_document(document_id: UUID, session: CurrentSession) -> Document:
    with session.transaction() as conn:
        row = conn.execute(
            f"SELECT {DOCUMENT_COLUMNS} FROM documents WHERE id = %s", (document_id,)
        ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return Document.model_validate(row)


@router.post(
    "/documents",
    response_model=Document,
    status_code=status.HTTP_201_CREATED,
    tags=["documents"],
    responses={**_UNAUTHORIZED, **_FORBIDDEN},
)
def create_document(payload: DocumentCreate, session: CurrentSession) -> Document:
    try:
        with session.transaction() as conn:
            row = conn.execute(
                "INSERT INTO documents (owner_id, group_id, title, body) VALUES (%s, %s, %s, %s) "
                f"RETURNING {DOCUMENT_COLUMNS}",
                (session.user_id, payload.group_id, payload.title, payload.body),
            ).fetchone()
    except errors.InsufficientPrivilege:
        # Row-level security rejected the new row. Two different causes need two messages:
        # a viewer can see the group but not write to it; a non-member cannot do either.
        raise _cannot_write_to_group(session, payload.group_id) from None
    except errors.ForeignKeyViolation:
        # The only foreign key RLS lets us reach is owner_id: the user is not in the directory.
        raise _unknown_user() from None
    if row is None:
        raise RuntimeError("INSERT ... RETURNING produced no row")
    return Document.model_validate(row)


@router.patch(
    "/documents/{document_id}",
    response_model=Document,
    tags=["documents"],
    responses={**_UNAUTHORIZED, **_FORBIDDEN, **_NOT_FOUND},
)
def update_document(
    document_id: UUID, payload: DocumentUpdate, session: CurrentSession
) -> Document:
    fields = payload.model_dump(exclude_unset=True)  # keys come from the model, not the client
    assignments = sql.SQL(", ").join(
        sql.SQL("{} = %s").format(sql.Identifier(name)) for name in fields
    )
    query = sql.SQL(
        "UPDATE documents SET {assignments}, updated_at = now() WHERE id = %s RETURNING {columns}"
    ).format(assignments=assignments, columns=sql.SQL(DOCUMENT_COLUMNS))
    with session.transaction() as conn:
        row = conn.execute(query, [*fields.values(), document_id]).fetchone()
        if row is None:
            raise _forbidden_or_missing(conn, document_id)
    return Document.model_validate(row)


@router.delete(
    "/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    tags=["documents"],
    responses={**_UNAUTHORIZED, **_FORBIDDEN, **_NOT_FOUND},
)
def delete_document(document_id: UUID, session: CurrentSession) -> None:
    with session.transaction() as conn:
        row = conn.execute(
            "DELETE FROM documents WHERE id = %s RETURNING id", (document_id,)
        ).fetchone()
        if row is None:
            raise _forbidden_or_missing(conn, document_id)


PROVENANCE_COLUMNS = (
    "id, trace_id, task_id, kind, actor_id, base_sha, head_sha, payload, occurred_at"
)


@router.post(
    "/provenance",
    response_model=ProvenanceEvent,
    status_code=status.HTTP_201_CREATED,
    tags=["provenance"],
    responses=_UNAUTHORIZED,
)
def record_event(payload: ProvenanceEventCreate, session: CurrentSession) -> ProvenanceEvent:
    """Append one event to the provenance log. The actor is the authenticated caller."""
    try:
        with session.transaction() as conn:
            row = conn.execute(
                "INSERT INTO provenance_events "
                "(trace_id, task_id, kind, actor_id, base_sha, head_sha, payload) "
                f"VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING {PROVENANCE_COLUMNS}",
                (
                    payload.trace_id,
                    payload.task_id,
                    payload.kind,
                    session.user_id,
                    payload.base_sha,
                    payload.head_sha,
                    Jsonb(payload.payload),
                ),
            ).fetchone()
    except errors.ForeignKeyViolation:
        raise _unknown_user() from None
    if row is None:
        raise RuntimeError("INSERT ... RETURNING produced no row")
    return ProvenanceEvent.model_validate(row)


@router.get(
    "/provenance",
    response_model=list[ProvenanceEvent],
    tags=["provenance"],
    responses=_UNAUTHORIZED,
)
def list_events(
    session: CurrentSession,
    trace_id: Annotated[str, Query(pattern=TRACE_ID_PATTERN)],
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[ProvenanceEvent]:
    """The timeline of one trace, oldest first."""
    with session.transaction() as conn:
        rows = conn.execute(
            f"SELECT {PROVENANCE_COLUMNS} FROM provenance_events WHERE trace_id = %s "
            "ORDER BY occurred_at, id LIMIT %s",
            (trace_id, limit),
        ).fetchall()
    return [ProvenanceEvent.model_validate(r) for r in rows]


def _operation_id(route: APIRoute) -> str:
    # Function names become client method names: list_documents, create_document, ...
    return route.name


def create_app(
    settings: Settings | None = None, key_resolver: KeyResolver | None = None
) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.pool = open_pool(settings.database_url, max_size=settings.pool_max_size)
        try:
            yield
        finally:
            app.state.pool.close()

    app = FastAPI(
        title="Lab API",
        version="0.1.0",
        description="Documents guarded by Postgres row-level security.",
        lifespan=lifespan,
        generate_unique_id_function=_operation_id,
    )
    app.state.authenticator = build_authenticator(settings, key_resolver)
    app.include_router(router)
    return app


app = create_app()
