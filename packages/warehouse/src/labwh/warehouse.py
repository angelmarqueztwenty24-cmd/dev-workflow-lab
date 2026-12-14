"""The analytics store: DuckDB tables fed by outbox events.

Two tables, the classic split:

- `fact_events`: one row per event ever received, append-only history ("what happened").
- `dim_documents`: one row per document, its latest known state ("what is true now").

The store must end in the same state however events arrive. Delivery is at-least-once (an event
can come twice) and can be out of order (a transaction that started earlier can commit later,
ADR 0005). Two rules make that safe:

1. Facts are keyed by event id, so a duplicate is ignored.
2. A document row only moves forward: an event is applied only if its id is higher than the
   `last_event_id` already stored (last write wins by event id). A delete keeps a tombstone
   row, otherwise a late update could bring a deleted document back.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

import duckdb

EVENT_TYPES = frozenset({"document.created", "document.updated", "document.deleted"})

SCHEMA = """
CREATE TABLE IF NOT EXISTS fact_events (
  event_id    BIGINT PRIMARY KEY,
  event_type  VARCHAR NOT NULL,
  document_id UUID NOT NULL,
  actor_id    UUID,
  occurred_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS dim_documents (
  document_id   UUID PRIMARY KEY,
  owner_id      UUID NOT NULL,
  group_id      UUID,
  title_length  INTEGER NOT NULL,
  body_length   INTEGER NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL,
  updated_at    TIMESTAMPTZ NOT NULL,
  deleted       BOOLEAN NOT NULL,
  last_event_id BIGINT NOT NULL
);
"""


@dataclass(frozen=True)
class Event:
    """One outbox row, as delivered to the warehouse."""

    id: int
    event_type: str
    aggregate_id: UUID
    payload: Mapping[str, Any]
    occurred_at: datetime


@dataclass(frozen=True)
class Viewer:
    """Who is asking: a user and the groups they belong to.

    The warehouse does not decide membership. Postgres does (load it with labwh.viewer), and the
    warehouse only filters on the answer. A Viewer with no groups still sees its own documents.
    """

    user_id: UUID
    group_ids: frozenset[UUID]


# The same rule as the documents SELECT policy in db/migrations/0001_init.sql: you see a
# document if you own it or it belongs to one of your groups. Plus: deleted ones are gone.
# test_parity.py compares this filter with the real policy for every user in the matrix.
_VISIBLE = "(NOT d.deleted AND (d.owner_id = ? OR list_contains(CAST(? AS UUID[]), d.group_id)))"


@dataclass(frozen=True)
class DocumentRow:
    document_id: UUID
    owner_id: UUID
    group_id: UUID | None
    title_length: int
    body_length: int
    deleted: bool
    last_event_id: int


def _uuid_or_none(value: Any) -> UUID | None:
    return None if value is None else UUID(str(value))


class Warehouse:
    def __init__(self, conn: duckdb.DuckDBPyConnection) -> None:
        self._conn = conn

    @classmethod
    def open(cls, path: str) -> "Warehouse":
        """Open (and create if needed) a warehouse file, or ":memory:" for tests."""
        conn = duckdb.connect(path)
        conn.execute("SET TimeZone = 'UTC'")  # "per day" means UTC days, whatever the machine is
        conn.execute(SCHEMA)
        return cls(conn)

    def close(self) -> None:
        self._conn.close()

    def apply(self, events: Sequence[Event]) -> None:
        """Apply a batch atomically and idempotently.

        Cost: O(B) statements for B events, each a primary-key probe (O(log N)). That is fine
        at lab scale. For bulk loads DuckDB is much faster with set-based inserts (an Appender
        or a staged table); that is an optimisation to make after measuring, not before.
        """
        for event in events:  # validate first: a bad event must not leave half a batch behind
            if event.event_type not in EVENT_TYPES:
                raise ValueError(f"unknown event type: {event.event_type!r}")
        self._conn.execute("BEGIN")
        try:
            for event in events:
                self._apply_one(event)
        except Exception:
            self._conn.execute("ROLLBACK")
            raise
        self._conn.execute("COMMIT")

    def _apply_one(self, event: Event) -> None:
        p = event.payload
        self._conn.execute(
            "INSERT INTO fact_events VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
            [
                event.id,
                event.event_type,
                event.aggregate_id,
                _uuid_or_none(p.get("actor_id")),
                event.occurred_at,
            ],
        )
        self._conn.execute(
            """
            INSERT INTO dim_documents
            VALUES (?, ?, ?, ?, ?, CAST(? AS TIMESTAMPTZ), CAST(? AS TIMESTAMPTZ), ?, ?)
            ON CONFLICT (document_id) DO UPDATE SET
              owner_id = excluded.owner_id,
              group_id = excluded.group_id,
              title_length = excluded.title_length,
              body_length = excluded.body_length,
              updated_at = excluded.updated_at,
              deleted = excluded.deleted,
              last_event_id = excluded.last_event_id
            WHERE excluded.last_event_id > dim_documents.last_event_id
            """,
            [
                event.aggregate_id,
                UUID(str(p["owner_id"])),
                _uuid_or_none(p.get("group_id")),
                int(p["title_length"]),
                int(p["body_length"]),
                str(p["created_at"]),
                str(p["updated_at"]),
                event.event_type == "document.deleted",
                event.id,
            ],
        )

    def document(self, document_id: UUID) -> DocumentRow | None:
        row = self._conn.execute(
            "SELECT document_id, owner_id, group_id, title_length, body_length, deleted, "
            "last_event_id FROM dim_documents WHERE document_id = ?",
            [document_id],
        ).fetchone()
        return None if row is None else DocumentRow(*row)

    def event_count(self) -> int:
        row = self._conn.execute("SELECT count(*) FROM fact_events").fetchone()
        assert row is not None
        return int(row[0])

    @staticmethod
    def _scope(viewer: Viewer) -> list[object]:
        return [viewer.user_id, [str(g) for g in sorted(viewer.group_ids)]]

    def visible_document_ids(self, viewer: Viewer) -> set[UUID]:
        """Cost: one scan of the two columns the filter touches, O(N) for N documents."""
        rows = self._conn.execute(
            f"SELECT d.document_id FROM dim_documents d WHERE {_VISIBLE}", self._scope(viewer)
        ).fetchall()
        return {r[0] for r in rows}

    def documents_per_group(self, viewer: Viewer) -> list[tuple[UUID | None, int]]:
        """Visible documents per group, largest first. A group of None means private."""
        rows = self._conn.execute(
            f"""
            SELECT d.group_id, count(*) AS n FROM dim_documents d
            WHERE {_VISIBLE}
            GROUP BY d.group_id ORDER BY n DESC, d.group_id NULLS LAST
            """,
            self._scope(viewer),
        ).fetchall()
        return [(r[0], int(r[1])) for r in rows]

    def events_per_day(self, viewer: Viewer) -> list[tuple[date, int]]:
        """Events on visible documents per UTC day, oldest day first.

        Cost: a hash join of facts to the document dimension, then one aggregate: O(F + N).
        """
        rows = self._conn.execute(
            f"""
            SELECT CAST(f.occurred_at AT TIME ZONE 'UTC' AS DATE) AS day, count(*)
            FROM fact_events f JOIN dim_documents d USING (document_id)
            WHERE {_VISIBLE}
            GROUP BY day ORDER BY day
            """,
            self._scope(viewer),
        ).fetchall()
        return [(r[0], int(r[1])) for r in rows]
