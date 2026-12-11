"""pytest plugin shared by every test suite: a throwaway migrated database and the seeded
users matrix.

Why a real Postgres and no mocks here: the thing under test IS the database's row-level
security. A mocked database would only prove that the mock agrees with itself. Mocks belong
at the edges instead (msw for the web app in a later lab).

The tests never touch your dev database. They drop and recreate a database named "labtest".
"""

import os
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from .config import Settings
from .db_admin import DEFAULT_ADMIN_URL, apply_migrations, run_sql_file
from .main import create_app

# apps/api/src/labapi/testing.py -> repository root
ROOT = Path(__file__).resolve().parents[4]
TEST_DB = "labtest"

# The users matrix (see db/seed/matrix.sql).
USERS: dict[str, UUID] = {
    "alice": UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"),
    "bob": UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"),
    "carol": UUID("cccccccc-cccc-4ccc-8ccc-cccccccccccc"),
    "dave": UUID("dddddddd-dddd-4ddd-8ddd-dddddddddddd"),
    "erin": UUID("11111111-1111-4111-8111-111111111111"),
}
GROUPS: dict[str, UUID] = {
    "eng": UUID("eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee"),
    "sales": UUID("55555555-5555-4555-8555-555555555555"),
}
DOCS: dict[str, UUID] = {
    "Eng roadmap": UUID("d0c00000-0000-4000-8000-000000000001"),
    "Sales plan": UUID("d0c00000-0000-4000-8000-000000000002"),
    "Bob notes": UUID("d0c00000-0000-4000-8000-000000000003"),
    "Eng retro": UUID("d0c00000-0000-4000-8000-000000000004"),
    "Alice draft": UUID("d0c00000-0000-4000-8000-000000000005"),
}


@pytest.fixture(scope="session")
def admin_conninfo() -> str:
    """Admin connection to a freshly created, fully migrated test database."""
    base = os.environ.get("LAB_DATABASE_ADMIN_URL", DEFAULT_ADMIN_URL)
    try:
        with psycopg.connect(base, autocommit=True, connect_timeout=3) as conn:
            conn.execute(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)")
            conn.execute(f"CREATE DATABASE {TEST_DB}")
    except psycopg.OperationalError as exc:
        pytest.exit(f"Cannot reach Postgres ({exc}). Start it with: just db-up", returncode=2)
    conninfo = make_conninfo(base, dbname=TEST_DB)
    apply_migrations(conninfo, ROOT / "db" / "migrations")
    return conninfo


@pytest.fixture(scope="session")
def app_conninfo(admin_conninfo: str) -> str:
    """Connection as app_user: the role the API uses, subject to row-level security."""
    return make_conninfo(admin_conninfo, user="app_user", password="app_user")


@pytest.fixture
def seeded(admin_conninfo: str) -> None:
    """Reset the test database to exactly the users matrix before each test."""
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        conn.execute("TRUNCATE users, groups, memberships, documents CASCADE")
    run_sql_file(admin_conninfo, ROOT / "db" / "seed" / "matrix.sql")


@pytest.fixture
def api_client(app_conninfo: str, seeded: None) -> Iterator[TestClient]:
    """The real app, in-process, talking to the real (seeded) database as app_user."""
    app = create_app(Settings(database_url=app_conninfo))
    with TestClient(app) as client:
        yield client
