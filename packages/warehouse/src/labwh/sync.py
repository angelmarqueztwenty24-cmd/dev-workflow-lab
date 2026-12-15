"""The sync worker: outbox (Postgres) to warehouse (DuckDB).

One run is one Postgres transaction:

    claim unpublished rows (locked)  ->  hand them to the warehouse  ->  mark published  ->  COMMIT

Failure analysis, because this is the whole point of the pattern:

- Warehouse raises: the transaction rolls back, rows stay unpublished, the next run retries.
- Process dies after the warehouse took the events but before COMMIT: the rows are still
  unpublished, so they are delivered again. The warehouse ignores duplicates (see warehouse.py).
  That is "at-least-once delivery plus an idempotent consumer", which is how exactly-once
  *effects* are built in practice.
- Two workers: FOR UPDATE SKIP LOCKED makes the second one skip rows the first holds, so they
  never process the same event and never block each other.
- An event that commits late is not skipped: we remember no "last id", we just ask for rows
  that are still unpublished (ADR 0005).
"""

from typing import Protocol

import psycopg
from psycopg.rows import tuple_row

from .warehouse import Event

# The partial index outbox_unpublished_idx (migration 0004) serves exactly this query:
# O(log U + B) for U unpublished rows and a batch of B, however large the history is.
CLAIM_SQL = """
SELECT id, event_type, aggregate_id, payload, occurred_at
FROM outbox_events
WHERE published_at IS NULL
ORDER BY id
LIMIT %s
FOR UPDATE SKIP LOCKED
"""


class Sink(Protocol):
    def apply(self, events: "list[Event]") -> None: ...


def claim_batch(conn: psycopg.Connection, limit: int) -> list[Event]:
    """Lock and return up to `limit` unpublished events, oldest id first.

    The locks last until the caller's transaction ends.
    """
    with conn.cursor(row_factory=tuple_row) as cur:
        cur.execute(CLAIM_SQL, (limit,))
        return [
            Event(id=r[0], event_type=r[1], aggregate_id=r[2], payload=r[3], occurred_at=r[4])
            for r in cur.fetchall()
        ]


def sync_once(conninfo: str, sink: Sink, *, batch_size: int = 100) -> int:
    """Deliver one batch. Returns how many events were delivered (0 means nothing to do)."""
    with psycopg.connect(conninfo) as conn:  # the `with` commits on success, rolls back on error
        events = claim_batch(conn, batch_size)
        if not events:
            return 0
        sink.apply(events)
        conn.execute(
            "UPDATE outbox_events SET published_at = now() WHERE id = ANY(%s)",
            ([e.id for e in events],),
        )
    return len(events)


def sync_all(conninfo: str, sink: Sink, *, batch_size: int = 100) -> int:
    """Keep delivering batches until the outbox is empty. Returns the total delivered."""
    total = 0
    while (n := sync_once(conninfo, sink, batch_size=batch_size)) > 0:
        total += n
    return total
