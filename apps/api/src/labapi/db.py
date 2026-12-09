"""Connection pool and the per-request unit of work.

The rule this module enforces: every query runs inside a transaction that first tells Postgres
who the caller is. Row-level security then does the filtering.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Annotated, Any
from uuid import UUID

import psycopg
from fastapi import Depends, Request
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .auth import current_user_id

Conn = psycopg.Connection[dict[str, Any]]


def open_pool(conninfo: str, *, max_size: int = 5) -> ConnectionPool[Conn]:
    pool: ConnectionPool[Conn] = ConnectionPool(
        conninfo,
        min_size=1,
        max_size=max_size,
        kwargs={"row_factory": dict_row},
        open=False,
    )
    pool.open(wait=True, timeout=10)
    return pool


@dataclass(frozen=True)
class Session:
    """A capability scoped to one request: a pool plus the caller's identity."""

    pool: ConnectionPool[Conn]
    user_id: UUID

    @contextmanager
    def transaction(self) -> Iterator[Conn]:
        # Leaving the block commits; an exception rolls back. Either way the connection goes
        # back to the pool clean.
        with self.pool.connection() as conn:
            # is_local = true: the setting lives only until this transaction ends. With a
            # session-level SET, a pooled connection would leak this identity into whichever
            # request borrows it next. That would be an authorization bug, not a cosmetic one.
            conn.execute("SELECT set_config('app.user_id', %s, true)", (str(self.user_id),))
            yield conn


def get_session(request: Request, user_id: Annotated[UUID, Depends(current_user_id)]) -> Session:
    return Session(pool=request.app.state.pool, user_id=user_id)


# Declare a route parameter as `session: CurrentSession` to get an identified Session.
CurrentSession = Annotated[Session, Depends(get_session)]
