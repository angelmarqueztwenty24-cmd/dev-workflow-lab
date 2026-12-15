"""Reports are always asked on behalf of a Viewer.

Postgres row-level security does not follow data into the warehouse, so every report takes an
explicit Viewer (a user id plus the group ids that user belongs to) and filters on it. The
rule is the same as the documents policy: you see a document if you own it or it belongs to one
of your groups. A viewer with nothing sees nothing.
"""

from datetime import UTC, date, datetime
from uuid import UUID

import pytest
from labwh.warehouse import Event, Viewer, Warehouse

ALICE = UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa")
BOB = UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
CAROL = UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc")
ENG = UUID("eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee")
SALES = UUID("55555555-5555-4555-8555-555555555555")


def doc(n: int) -> UUID:
    return UUID(f"d0c00000-0000-4000-8000-0000000002{n:02d}")


def created(event_id: int, n: int, owner: UUID, group: UUID | None, day: int = 12) -> Event:
    when = datetime(2026, 12, day, 9, 0, tzinfo=UTC)
    return Event(
        id=event_id,
        event_type="document.created",
        aggregate_id=doc(n),
        occurred_at=when,
        payload={
            "document_id": str(doc(n)),
            "owner_id": str(owner),
            "group_id": None if group is None else str(group),
            "title_length": 5,
            "body_length": 50,
            "created_at": when.isoformat(),
            "updated_at": when.isoformat(),
            "actor_id": str(owner),
        },
    )


@pytest.fixture
def wh() -> Warehouse:
    w = Warehouse.open(":memory:")
    w.apply(
        [
            created(1, 1, ALICE, ENG, day=10),  # eng, by alice
            created(2, 2, BOB, ENG, day=11),  # eng, by bob
            created(3, 3, CAROL, SALES, day=11),  # sales, by carol
            created(4, 4, BOB, None, day=12),  # bob's private note
            created(5, 5, ALICE, ENG, day=12),  # eng, by alice, deleted below
        ]
    )
    w.apply(
        [
            Event(
                6,
                "document.deleted",
                doc(5),
                created(5, 5, ALICE, ENG).payload,
                created(6, 5, ALICE, ENG).occurred_at,
            )
        ]
    )
    return w


def test_a_member_sees_their_group_and_their_own_private_documents(wh: Warehouse) -> None:
    bob = Viewer(user_id=BOB, group_ids=frozenset({ENG}))
    assert wh.visible_document_ids(bob) == {doc(1), doc(2), doc(4)}


def test_someone_else_private_documents_stay_invisible(wh: Warehouse) -> None:
    alice = Viewer(user_id=ALICE, group_ids=frozenset({ENG, SALES}))
    assert doc(4) not in wh.visible_document_ids(alice)  # bob's private note


def test_deleted_documents_are_not_visible(wh: Warehouse) -> None:
    alice = Viewer(user_id=ALICE, group_ids=frozenset({ENG, SALES}))
    assert doc(5) not in wh.visible_document_ids(alice)


def test_a_viewer_with_no_groups_and_no_documents_sees_nothing(wh: Warehouse) -> None:
    stranger = Viewer(user_id=UUID(int=1), group_ids=frozenset())
    assert wh.visible_document_ids(stranger) == set()
    assert wh.documents_per_group(stranger) == []
    assert wh.events_per_day(stranger) == []


def test_documents_per_group_counts_only_what_the_viewer_may_see(wh: Warehouse) -> None:
    bob = Viewer(user_id=BOB, group_ids=frozenset({ENG}))
    assert wh.documents_per_group(bob) == [(ENG, 2), (None, 1)]  # largest first; None = private


def test_events_per_day_counts_events_on_visible_documents(wh: Warehouse) -> None:
    carol = Viewer(user_id=CAROL, group_ids=frozenset({SALES}))
    assert wh.events_per_day(carol) == [(date(2026, 12, 11), 1)]
    bob = Viewer(user_id=BOB, group_ids=frozenset({ENG}))
    assert wh.events_per_day(bob) == [
        (date(2026, 12, 10), 1),
        (date(2026, 12, 11), 1),
        (date(2026, 12, 12), 1),
    ]


def test_groups_are_ordered_by_size_not_by_id(wh: Warehouse) -> None:
    """ENG has 2 documents and SALES 1, though SALES sorts first by id."""
    alice = Viewer(user_id=ALICE, group_ids=frozenset({ENG, SALES}))
    assert wh.documents_per_group(alice) == [(ENG, 2), (SALES, 1)]
