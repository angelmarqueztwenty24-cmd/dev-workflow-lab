"""Characterization: changes made through the real HTTP API produce outbox events.

No API code knows about the outbox (the trigger does it), so this test is the proof that the
guarantee holds for every path that writes documents, including paths added later. It passed
the moment it was written, which is the point: the behaviour came from step 1, not from new code.
"""

import psycopg
from fastapi.testclient import TestClient
from labapi.testing import USERS

DOCS = "/documents"


def test_api_writes_leave_events_with_the_right_actor(
    api_client: TestClient, admin_conninfo: str
) -> None:
    alice = {"X-User-Id": str(USERS["alice"])}
    created = api_client.post(DOCS, json={"title": "Plan", "body": "x"}, headers=alice)
    assert created.status_code == 201
    doc_id = created.json()["id"]
    assert (
        api_client.patch(f"{DOCS}/{doc_id}", json={"title": "Plan v2"}, headers=alice).status_code
        == 200
    )
    assert api_client.delete(f"{DOCS}/{doc_id}", headers=alice).status_code == 204

    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        rows = conn.execute(
            "SELECT event_type, payload->>'actor_id' FROM outbox_events ORDER BY id"
        ).fetchall()
    assert rows == [
        ("document.created", str(USERS["alice"])),
        ("document.updated", str(USERS["alice"])),
        ("document.deleted", str(USERS["alice"])),
    ]


def test_a_refused_write_leaves_no_event(api_client: TestClient, admin_conninfo: str) -> None:
    bob = {"X-User-Id": str(USERS["bob"])}
    eng_roadmap = "d0c00000-0000-4000-8000-000000000001"  # alice's document: bob may not edit it
    assert (
        api_client.patch(f"{DOCS}/{eng_roadmap}", json={"title": "hijack"}, headers=bob).status_code
        == 403
    )
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        assert conn.execute("SELECT count(*) FROM outbox_events").fetchone() == (0,)
