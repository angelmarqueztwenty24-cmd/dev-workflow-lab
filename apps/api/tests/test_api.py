"""HTTP-level tests: the real app, in-process, against the real seeded database."""

from fastapi.testclient import TestClient
from labapi.config import Settings
from labapi.main import create_app
from labapi.testing import DOCS, GROUPS, USERS

UNKNOWN_USER = "99999999-9999-4999-8999-999999999999"


def as_user(name: str) -> dict[str, str]:
    return {"X-User-Id": str(USERS[name])}


def test_health_needs_no_identity(api_client: TestClient) -> None:
    response = api_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_documents_require_an_identity(api_client: TestClient) -> None:
    assert api_client.get("/documents").status_code == 401
    assert api_client.get("/documents", headers={"X-User-Id": "not-a-uuid"}).status_code == 401


def test_me_lists_the_callers_groups(api_client: TestClient) -> None:
    body = api_client.get("/me", headers=as_user("alice")).json()
    assert body["user_id"] == str(USERS["alice"])
    assert [g["name"] for g in body["groups"]] == ["eng", "sales"]
    assert api_client.get("/me", headers=as_user("dave")).json()["groups"] == []


def test_list_only_returns_visible_documents(api_client: TestClient) -> None:
    titles = {
        d["title"] for d in api_client.get("/documents", headers=as_user("carol")).json()["items"]
    }
    assert titles == {"Sales plan"}


def test_invisible_document_is_404_not_403(api_client: TestClient) -> None:
    # Carol cannot read the Eng roadmap, so she must not even learn that it exists.
    response = api_client.get(f"/documents/{DOCS['Eng roadmap']}", headers=as_user("carol"))
    assert response.status_code == 404


def test_create_makes_the_caller_the_owner(api_client: TestClient) -> None:
    created = api_client.post(
        "/documents", json={"title": "Dave's note", "body": "hello"}, headers=as_user("dave")
    )
    assert created.status_code == 201
    assert created.json()["owner_id"] == str(USERS["dave"])
    assert created.json()["group_id"] is None
    doc_id = created.json()["id"]
    assert api_client.get(f"/documents/{doc_id}", headers=as_user("dave")).status_code == 200
    assert api_client.get(f"/documents/{doc_id}", headers=as_user("alice")).status_code == 404


def test_create_in_a_group_you_are_not_in_is_403(api_client: TestClient) -> None:
    response = api_client.post(
        "/documents",
        json={"title": "sneaky", "group_id": str(GROUPS["eng"])},
        headers=as_user("dave"),
    )
    assert response.status_code == 403


def test_create_as_unknown_user_is_401(api_client: TestClient) -> None:
    response = api_client.post(
        "/documents", json={"title": "ghost"}, headers={"X-User-Id": UNKNOWN_USER}
    )
    assert response.status_code == 401


def test_create_validates_the_payload(api_client: TestClient) -> None:
    response = api_client.post("/documents", json={"title": ""}, headers=as_user("alice"))
    assert response.status_code == 422


def test_update_distinguishes_owner_member_and_stranger(api_client: TestClient) -> None:
    url = f"/documents/{DOCS['Eng roadmap']}"
    patch = {"title": "Eng roadmap v2"}
    assert api_client.patch(url, json=patch, headers=as_user("alice")).status_code == 200
    assert api_client.patch(url, json=patch, headers=as_user("bob")).status_code == 403
    assert api_client.patch(url, json=patch, headers=as_user("carol")).status_code == 404
    assert api_client.patch(url, json=patch, headers=as_user("dave")).status_code == 404


def test_update_rejects_an_empty_patch(api_client: TestClient) -> None:
    url = f"/documents/{DOCS['Eng roadmap']}"
    assert api_client.patch(url, json={}, headers=as_user("alice")).status_code == 422


def test_delete_distinguishes_owner_member_and_stranger(api_client: TestClient) -> None:
    url = f"/documents/{DOCS['Eng retro']}"  # owned by bob, shared with eng
    assert api_client.delete(url, headers=as_user("alice")).status_code == 403
    assert api_client.delete(url, headers=as_user("carol")).status_code == 404
    assert api_client.delete(url, headers=as_user("bob")).status_code == 204
    assert api_client.delete(url, headers=as_user("bob")).status_code == 404


def test_pooled_connection_never_leaks_identity(app_conninfo: str, seeded: None) -> None:
    """Pool of one: two requests are forced onto the same connection."""
    app = create_app(Settings(database_url=app_conninfo, pool_max_size=1, auth_mode="dev-header"))
    with TestClient(app) as client:
        alice = client.get("/documents", headers=as_user("alice")).json()["items"]
        dave = client.get("/documents", headers=as_user("dave")).json()["items"]
    assert len(alice) == 4
    assert dave == []


def test_pages_cover_every_visible_document_exactly_once(api_client: TestClient) -> None:
    # The seed inserts all documents in one statement, so created_at ties: the id tie-breaker
    # is what makes the pages stable. Walk the pages with limit=1 to stress every boundary.
    seen: list[str] = []
    cursor: str | None = None
    for _ in range(10):  # a guard so a broken cursor cannot loop forever
        params: dict[str, str | int] = {"limit": 1}
        if cursor:
            params["after"] = cursor
        page = api_client.get("/documents", params=params, headers=as_user("alice")).json()
        seen += [d["title"] for d in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert sorted(seen) == ["Alice draft", "Eng retro", "Eng roadmap", "Sales plan"]
    assert len(seen) == len(set(seen))


def test_cursor_does_not_widen_what_you_can_see(api_client: TestClient) -> None:
    # A cursor is only a position. Carol using Alice's cursor still sees only her own rows.
    alice = api_client.get("/documents", params={"limit": 1}, headers=as_user("alice")).json()
    carol = api_client.get(
        "/documents", params={"after": alice["next_cursor"]}, headers=as_user("carol")
    ).json()
    assert {d["title"] for d in carol["items"]} <= {"Sales plan"}


def test_garbled_cursor_is_400(api_client: TestClient) -> None:
    response = api_client.get("/documents", params={"after": "garbage"}, headers=as_user("alice"))
    assert response.status_code == 400
