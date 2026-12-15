"""Who may ask for what is Postgres's decision, so the Viewer is loaded from Postgres.

The query runs as app_user with the user's identity set, so row-level security on `memberships`
returns exactly that user's rows. The warehouse never sees the memberships table.
"""

from uuid import UUID

import psycopg

from .warehouse import Viewer


def load_viewer(app_conninfo: str, user_id: UUID) -> Viewer:
    with psycopg.connect(app_conninfo) as conn, conn.transaction():
        conn.execute("SELECT set_config('app.user_id', %s, true)", (str(user_id),))
        rows = conn.execute("SELECT group_id FROM memberships").fetchall()
    return Viewer(user_id=user_id, group_ids=frozenset(r[0] for r in rows))
