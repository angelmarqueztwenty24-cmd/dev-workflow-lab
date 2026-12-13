"""A 403 should tell the caller the real reason, because the fix is different for each."""

from fastapi.testclient import TestClient
from labapi.testing import GROUPS, USERS


def create_in_eng(client: TestClient, user: str) -> tuple[int, str]:
    response = client.post(
        "/documents",
        json={"title": "x", "group_id": str(GROUPS["eng"])},
        headers={"X-User-Id": str(USERS[user])},
    )
    return response.status_code, response.json().get("detail", "")


def test_a_viewer_is_told_their_role_is_read_only(api_client: TestClient) -> None:
    status, detail = create_in_eng(api_client, "erin")
    assert status == 403
    assert "read-only" in detail


def test_a_non_member_is_told_they_are_not_a_member(api_client: TestClient) -> None:
    status, detail = create_in_eng(api_client, "carol")
    assert status == 403
    assert "not a member" in detail


def test_a_member_can_still_create(api_client: TestClient) -> None:
    status, _ = create_in_eng(api_client, "alice")
    assert status == 201
