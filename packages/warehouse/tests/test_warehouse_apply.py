"""The warehouse's rules for turning events into rows, tested without any Postgres.

The warehouse receives events that may be duplicated (delivery is at-least-once) and may
arrive out of order (a transaction can commit late, ADR 0005). Its job is to end in the same
state anyway. DuckDB runs in memory here: no file, no server.
"""

from datetime import UTC, datetime
from itertools import permutations
from uuid import UUID

import pytest
from labwh.warehouse import Event, Warehouse

DOC = UUID("d0c00000-0000-4000-8000-000000000001")
OWNER = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
GROUP = UUID("eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee")
T0 = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)


def ev(event_id: int, kind: str, *, title_length: int = 10, minute: int = 0) -> Event:
    when = T0.replace(minute=minute)
    return Event(
        id=event_id,
        event_type=kind,
        aggregate_id=DOC,
        occurred_at=when,
        payload={
            "document_id": str(DOC),
            "owner_id": str(OWNER),
            "group_id": str(GROUP),
            "title_length": title_length,
            "body_length": 100,
            "created_at": T0.isoformat(),
            "updated_at": when.isoformat(),
            "actor_id": str(OWNER),
        },
    )


@pytest.fixture
def wh() -> Warehouse:
    return Warehouse.open(":memory:")


def test_created_event_adds_a_document_row(wh: Warehouse) -> None:
    wh.apply([ev(1, "document.created")])
    row = wh.document(DOC)
    assert row is not None
    assert (row.owner_id, row.group_id, row.title_length, row.deleted) == (OWNER, GROUP, 10, False)
    assert row.last_event_id == 1


def test_updated_event_changes_the_row(wh: Warehouse) -> None:
    wh.apply([ev(1, "document.created"), ev(2, "document.updated", title_length=25, minute=5)])
    row = wh.document(DOC)
    assert row is not None
    assert row.title_length == 25
    assert row.last_event_id == 2


def test_deleted_event_keeps_a_tombstone(wh: Warehouse) -> None:
    """The row stays, marked deleted. Without it a late event could bring the document back."""
    wh.apply([ev(1, "document.created"), ev(2, "document.deleted", minute=5)])
    row = wh.document(DOC)
    assert row is not None
    assert row.deleted is True


def test_delivering_the_same_events_twice_changes_nothing(wh: Warehouse) -> None:
    events = [ev(1, "document.created"), ev(2, "document.updated", title_length=25, minute=5)]
    wh.apply(events)
    first = wh.document(DOC)
    wh.apply(events)
    assert wh.document(DOC) == first
    assert wh.event_count() == 2


def test_an_older_event_arriving_late_is_ignored(wh: Warehouse) -> None:
    wh.apply([ev(5, "document.updated", title_length=50, minute=9)])
    wh.apply([ev(4, "document.created", title_length=10)])
    row = wh.document(DOC)
    assert row is not None
    assert row.title_length == 50
    assert row.last_event_id == 5


def test_a_late_update_cannot_resurrect_a_deleted_document(wh: Warehouse) -> None:
    wh.apply([ev(3, "document.deleted", minute=9)])
    wh.apply([ev(2, "document.updated", title_length=99, minute=5)])
    row = wh.document(DOC)
    assert row is not None
    assert row.deleted is True


def test_every_arrival_order_ends_in_the_same_state() -> None:
    events = [
        ev(1, "document.created"),
        ev(2, "document.updated", title_length=20, minute=2),
        ev(3, "document.updated", title_length=30, minute=3),
        ev(4, "document.deleted", minute=4),
    ]
    finals = set()
    for order in permutations(events):
        wh = Warehouse.open(":memory:")
        wh.apply(list(order))
        finals.add(wh.document(DOC))
    assert len(finals) == 1  # 24 orders, one outcome


def test_the_fact_table_keeps_every_event_even_superseded_ones(wh: Warehouse) -> None:
    wh.apply([ev(1, "document.created"), ev(2, "document.updated", minute=2)])
    wh.apply([ev(3, "document.updated", minute=3)])
    assert wh.event_count() == 3


def test_a_bad_event_rejects_the_whole_batch(wh: Warehouse) -> None:
    """Applying a batch is all or nothing, so a retry starts from a clean state."""
    with pytest.raises(ValueError, match="unknown event type"):
        wh.apply([ev(1, "document.created"), ev(2, "document.exploded")])
    assert wh.document(DOC) is None
    assert wh.event_count() == 0
