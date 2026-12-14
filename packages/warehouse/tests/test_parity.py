"""The warehouse must agree with Postgres row-level security about who can see what.

The visibility rule exists twice now: once as an RLS policy, once as a SQL filter in the
warehouse. Two copies of a security rule drift apart unless a test compares them. This one
asks both for every user in the matrix and demands identical answers.
"""

import psycopg
import pytest
from labapi.testing import USERS
from labwh.sync import sync_all
from labwh.viewer import load_viewer
from labwh.warehouse import Warehouse


@pytest.fixture
def synced(admin_conninfo: str, seeded: None) -> Warehouse:
    """A warehouse holding the whole matrix, delivered through the real outbox."""
    with psycopg.connect(admin_conninfo, autocommit=True) as conn:
        # The seed's own events were cleared by the fixture; touching every row re-emits them.
        conn.execute("UPDATE documents SET title = title")
        conn.execute("DELETE FROM documents WHERE title = 'Alice draft'")
    wh = Warehouse.open(":memory:")
    sync_all(admin_conninfo, wh)
    return wh


@pytest.mark.parametrize("name", sorted(USERS))
def test_warehouse_visibility_matches_postgres_rls(
    name: str, app_conninfo: str, synced: Warehouse
) -> None:
    user_id = USERS[name]
    with psycopg.connect(app_conninfo) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.user_id', %s, true)", (str(user_id),))
        rls_ids = {row[0] for row in conn.execute("SELECT id FROM documents")}
    viewer = load_viewer(app_conninfo, user_id)
    assert synced.visible_document_ids(viewer) == rls_ids
