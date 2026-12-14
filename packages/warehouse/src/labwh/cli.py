"""Command line for the warehouse. Run through `just warehouse-sync` and `just warehouse-report`.

Two roles, on purpose:

- `sync` is infrastructure. It connects as the admin role (LAB_DATABASE_ADMIN_URL) because it must
  read and mark the outbox, which the API role cannot touch.
- `report` acts for a person. It finds that user's groups as app_user under row-level security
  (LAB_DATABASE_URL), then asks the warehouse with that Viewer.
"""

import argparse
import os
import sys
from pathlib import Path

import psycopg

from .sync import sync_all
from .viewer import load_viewer
from .warehouse import Warehouse

DEFAULT_ADMIN_URL = "postgresql://postgres:postgres@127.0.0.1:47102/labdb"
DEFAULT_APP_URL = "postgresql://app_user:app_user@127.0.0.1:47102/labdb"
DEFAULT_WAREHOUSE_PATH = ".lab/warehouse.duckdb"


def _sync(batch: int, replay: bool) -> int:
    path = Path(os.environ.get("LAB_WAREHOUSE_PATH", DEFAULT_WAREHOUSE_PATH))
    path.parent.mkdir(parents=True, exist_ok=True)
    wh = Warehouse.open(str(path))
    try:
        admin = os.environ.get("LAB_DATABASE_ADMIN_URL", DEFAULT_ADMIN_URL)
        if replay:
            # Mark everything unpublished again. Safe because the warehouse ignores duplicates.
            with psycopg.connect(admin) as conn:
                conn.execute("UPDATE outbox_events SET published_at = NULL")
        delivered = sync_all(admin, wh, batch_size=batch)
    finally:
        wh.close()
    print(f"delivered {delivered} events")
    return 0


def _report(user: str) -> int:
    path = Path(os.environ.get("LAB_WAREHOUSE_PATH", DEFAULT_WAREHOUSE_PATH))
    if not path.exists():
        print("no warehouse yet: run `just warehouse-sync` first", file=sys.stderr)
        return 1
    admin = os.environ.get("LAB_DATABASE_ADMIN_URL", DEFAULT_ADMIN_URL)
    app = os.environ.get("LAB_DATABASE_URL", DEFAULT_APP_URL)
    with psycopg.connect(admin) as conn:
        row = conn.execute("SELECT id FROM users WHERE name = %s", (user,)).fetchone()
    if row is None:
        print(f"unknown user: {user}", file=sys.stderr)
        return 1
    viewer = load_viewer(app, row[0])
    with psycopg.connect(app) as conn:
        names = {r[0]: r[1] for r in conn.execute("SELECT id, name FROM groups")}
    wh = Warehouse.open(str(path))
    try:
        print(f"documents per group, as {user}")
        for group_id, count in wh.documents_per_group(viewer):
            label = "(private)" if group_id is None else names.get(group_id, str(group_id))
            print(f"  {label:<12}{count}")
        print("events per day")
        for day, count in wh.events_per_day(viewer):
            print(f"  {day}  {count}")
    finally:
        wh.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="labwh", description="Lab 03 warehouse")
    sub = parser.add_subparsers(dest="command", required=True)
    sync = sub.add_parser("sync", help="deliver pending outbox events to the warehouse")
    sync.add_argument("--batch", type=int, default=100, help="events per transaction")
    sync.add_argument(
        "--replay", action="store_true", help="resend every event, e.g. into a fresh warehouse"
    )
    report = sub.add_parser("report", help="show what one user may see")
    report.add_argument("--user", required=True, help="a name from the users matrix, e.g. alice")
    args = parser.parse_args(argv)
    if args.command == "sync":
        return _sync(args.batch, args.replay)
    return _report(args.user)
