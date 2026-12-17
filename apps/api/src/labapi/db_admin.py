"""Admin-side database tooling: apply migrations and run seed files.

This is a teaching-sized migration runner (about 25 lines of logic). For real projects use a
maintained tool such as dbmate or Atlas: they add rollback, checksums and drift detection.
It is not necessary to build your own once the idea is clear.

Connects as the admin role (LAB_DATABASE_ADMIN_URL), never as app_user.
"""

import argparse
import os
from pathlib import Path

import psycopg

# Matches infra/docker/compose.yaml. Dev-only credentials.
DEFAULT_ADMIN_URL = "postgresql://postgres:postgres@127.0.0.1:47102/labdb"

# Arbitrary constant. Holding this advisory lock serializes two migrators started at once.
_LOCK_ID = 7_272_001


def admin_url() -> str:
    return os.environ.get("LAB_DATABASE_ADMIN_URL", DEFAULT_ADMIN_URL)


def apply_migrations(conninfo: str, directory: Path) -> list[str]:
    """Apply each *.sql file once, in name order. Returns the versions applied by this call.

    Cost: O(F) to list and compare F files, plus one transaction per new file. Each file runs
    in its own transaction together with its bookkeeping row, so a failure leaves no
    half-applied migration behind.
    """
    applied_now: list[str] = []
    with psycopg.connect(conninfo, autocommit=True) as conn:
        conn.execute("SELECT pg_advisory_lock(%s)", (_LOCK_ID,))
        try:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
            )
            done = {row[0] for row in conn.execute("SELECT version FROM schema_migrations")}
            for path in sorted(directory.glob("*.sql")):
                if path.stem in done:
                    continue
                with conn.transaction():
                    conn.execute(path.read_text())
                    conn.execute(
                        "INSERT INTO schema_migrations (version) VALUES (%s)", (path.stem,)
                    )
                applied_now.append(path.stem)
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (_LOCK_ID,))
    return applied_now


def run_sql_file(conninfo: str, path: Path) -> None:
    """Run a whole SQL file in one transaction (used for seed data)."""
    with psycopg.connect(conninfo) as conn:
        conn.execute(path.read_text())


def main() -> None:
    parser = argparse.ArgumentParser(description="Lab database admin tasks")
    sub = parser.add_subparsers(dest="command", required=True)
    migrate = sub.add_parser("migrate", help="apply pending migrations")
    migrate.add_argument("directory", type=Path)
    seed = sub.add_parser("seed", help="run a seed file (replaces existing rows)")
    seed.add_argument("file", type=Path)
    apply = sub.add_parser("apply", help="run a SQL file as-is (no truncate), e.g. demo data")
    apply.add_argument("file", type=Path)
    args = parser.parse_args()

    if args.command == "migrate":
        applied = apply_migrations(admin_url(), args.directory)
        print("applied:", ", ".join(applied) if applied else "nothing to do")
    elif args.command == "apply":
        run_sql_file(admin_url(), args.file)
        print(f"applied {args.file}")
    else:
        with psycopg.connect(admin_url(), autocommit=True) as conn:
            conn.execute("TRUNCATE users, groups, memberships, documents, outbox_events CASCADE")
        run_sql_file(admin_url(), args.file)
        print(f"seeded from {args.file}")


if __name__ == "__main__":
    main()
