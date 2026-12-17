"""HTTP-level tests for the provenance log."""

from typing import Any

from fastapi.testclient import TestClient
from labapi.testing import USERS

TRACE = "trc_20261211_a1b2"
OTHER_TRACE = "trc_20261211_zzzz"
HEAD = "3b9e44a1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7"


def as_user(name: str) -> dict[str, str]:
    return {"X-User-Id": str(USERS[name])}


def post_event(client: TestClient, user: str, **fields: object) -> Any:
    body: dict[str, object] = {"trace_id": TRACE, "kind": "commit"}
    body.update(fields)
    return client.post("/provenance", json=body, headers=as_user(user))


def test_recording_an_event_returns_201_and_names_the_actor(api_client: TestClient) -> None:
    response = post_event(
        api_client, "alice", head_sha=HEAD, task_id="ENG-482", payload={"author": "agent-bot"}
    )
    assert response.status_code == 201
    body = response.json()
    assert body["actor_id"] == str(USERS["alice"])
    assert body["trace_id"] == TRACE
    assert body["payload"] == {"author": "agent-bot"}


def test_the_client_cannot_choose_the_actor(api_client: TestClient) -> None:
    # The actor is whoever the API authenticated. A body field naming someone else is rejected.
    response = post_event(api_client, "alice", actor_id=str(USERS["bob"]))
    assert response.status_code == 422


def test_a_malformed_trace_id_is_422(api_client: TestClient) -> None:
    assert post_event(api_client, "alice", trace_id="nope").status_code == 422


def test_timeline_lists_one_trace_in_order_for_any_signed_in_user(api_client: TestClient) -> None:
    post_event(api_client, "alice", kind="run_started")
    post_event(api_client, "alice", kind="commit", head_sha=HEAD)
    post_event(api_client, "bob", trace_id=OTHER_TRACE, kind="deployed")
    response = api_client.get("/provenance", params={"trace_id": TRACE}, headers=as_user("dave"))
    assert response.status_code == 200
    assert [e["kind"] for e in response.json()] == ["run_started", "commit"]


def test_timeline_requires_a_trace_id(api_client: TestClient) -> None:
    assert api_client.get("/provenance", headers=as_user("alice")).status_code == 422


def test_the_log_requires_an_identity(api_client: TestClient) -> None:
    assert api_client.get("/provenance", params={"trace_id": TRACE}).status_code == 401
    body = {"trace_id": TRACE, "kind": "commit"}
    assert api_client.post("/provenance", json=body).status_code == 401


def test_there_is_no_way_to_edit_or_delete_events(api_client: TestClient) -> None:
    assert api_client.patch("/provenance", headers=as_user("alice")).status_code == 405
    assert api_client.delete("/provenance", headers=as_user("alice")).status_code == 405


def test_the_demo_trace_loads_and_reads_back_in_order(
    api_client: TestClient, admin_conninfo: str
) -> None:
    # `just seed-demo` gives the Activity page something to show. Loading it twice must not
    # duplicate events, and the timeline must come back oldest first with the lifecycle kinds.
    from pathlib import Path

    from labapi.db_admin import run_sql_file

    demo = Path(__file__).resolve().parents[3] / "db" / "seed" / "demo-trace.sql"
    run_sql_file(admin_conninfo, demo)
    run_sql_file(admin_conninfo, demo)
    response = api_client.get(
        "/provenance", params={"trace_id": "trc_demo_one"}, headers=as_user("dave")
    )
    assert response.status_code == 200
    events = response.json()
    assert [e["kind"] for e in events] == [
        "run_started",
        "commit",
        "pr_opened",
        "review_approved",
        "ci_passed",
        "deployed",
    ]
    assert {e["actor_id"] for e in events} <= {str(USERS["alice"]), str(USERS["bob"])}
