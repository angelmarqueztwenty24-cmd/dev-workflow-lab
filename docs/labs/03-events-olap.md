# Lab 03: events and a warehouse (OLTP to OLAP)

**Goal.** Answer analytics questions ("how many documents per group, how much activity per day?") without touching the transactional database, and without losing, duplicating or leaking anything on the way. Every change to a document produces an event **in the same database transaction**. A worker moves those events into an embedded analytics database (DuckDB). Reports are always asked on behalf of a person, and the warehouse is proven to agree with Postgres row-level security about who can see what.

```
 API (app_user) ── INSERT/UPDATE/DELETE documents ──▶ Postgres ── trigger ──▶ outbox_events   (same transaction)
                                                                                   │
                                          labwh sync  (admin role, SKIP LOCKED, at-least-once)
                                                                                   ▼
                                      DuckDB file .lab/warehouse.duckdb: fact_events + dim_documents
                                                                                   │
                      report --user alice ── groups from Postgres under RLS ──▶ filtered SQL
```

## Before you start

```sh
git checkout main && git pull
just db-up && just migrate && just test           # 138 passed (migration 0004 does not exist yet)
git fetch origin feat/lab-03-events-olap
```

Read `docs/adr/0005-outbox-and-duckdb-warehouse.md` first. It compares the options and records why we chose the lightest one. The branch has a decision record, then **red** (tests only) and **green** (smallest change) pairs for six steps. Walk them with `git switch --detach <sha>`; `git switch feat/lab-03-events-olap` returns you to the tip. Steps 1 to 6 need only Postgres. No new services and **no new ports**: DuckDB is a file.

> After every `git switch --detach` run `uv sync --all-packages` once if `uv run` complains that `labwh` or `duckdb` is missing. Steps 2 onward use a new package, `packages/warehouse`.

## Concepts

- **OLTP vs OLAP.** OLTP (Postgres here) handles many small reads and writes of single rows, with strong consistency. OLAP answers questions that scan many rows and few columns: counts, sums, trends. A **columnar** store keeps each column together, so a query that touches two columns reads two columns, not whole rows.
- **Dual write (the bug).** "Save the row, then publish an event" can crash in between: the row exists with no event, or the event exists with no row. Never acceptable.
- **Transactional outbox.** Write the event as a row **in the same transaction** as the change. Commit keeps both, rollback discards both. A separate process delivers the events later. The atomicity comes from the database, not from your code being careful.
- **At-least-once delivery + idempotent consumer.** The worker can crash after delivering but before recording that it delivered, so it will deliver again. You cannot get "exactly once" delivery across two systems, but you can get exactly-once _effects_ by making the receiver ignore duplicates.
- **The ordering trap.** `bigserial` values are handed out before commit. Transaction A can get id 7 and commit after transaction B (id 8). A poller that remembers "last id seen = 8" never sees 7. Rolled-back transactions also leave gaps, so a gap cannot be told from an in-flight transaction. We avoid the trap by not remembering an id at all: the worker asks for rows still `published_at IS NULL`.
- **`FOR UPDATE SKIP LOCKED`.** "Lock the rows I select, and skip rows someone else has locked instead of waiting." It turns a table into a safe work queue: two workers never take the same row and never block each other.
- **Fact and dimension tables.** `fact_events` is history ("what happened", append-only). `dim_documents` is current state ("what is true now"). Almost every warehouse is built from these two shapes.
- **Last write wins by event id.** A document row moves forward only when an event with a higher id arrives. A deleted document keeps a **tombstone** row, otherwise a late `updated` event could resurrect it.
- **Security does not travel with data.** Row-level security lives in Postgres. Once data is copied into DuckDB the policies are gone. Every report must carry an explicit **Viewer** (user id plus group ids) and filter on it, and a test must prove the filter equals the policy.

## Design

| Piece            | Where                                          | Decision                                                                           |
| ---------------- | ---------------------------------------------- | ---------------------------------------------------------------------------------- |
| Decision record  | `docs/adr/0005-outbox-and-duckdb-warehouse.md` | outbox polled by a worker; DuckDB; Kafka, Debezium, ClickHouse as the upgrade path |
| Outbox table     | `db/migrations/0004_outbox.sql`                | `outbox_events`, partial index on unpublished rows, no privileges for `app_user`   |
| Event writer     | trigger `documents_outbox`                     | `SECURITY DEFINER`, fixed `search_path`; no API code can forget to emit an event   |
| Payload          | same migration                                 | ids, timestamps, sizes, actor. Never title or body                                 |
| Warehouse        | `packages/warehouse/src/labwh/warehouse.py`    | two tables, idempotent upsert guarded by `last_event_id`, batch applied atomically |
| Worker           | `packages/warehouse/src/labwh/sync.py`         | claim with `SKIP LOCKED`, apply, mark published, one transaction                   |
| Who may see what | `labwh/viewer.py`, `Viewer` in `warehouse.py`  | memberships read **as app_user under RLS**; warehouse only filters on the result   |
| Command line     | `labwh/cli.py`, `just warehouse-*`             | `sync` runs as admin (infrastructure), `report` acts for a user                    |
| Warehouse file   | `.lab/warehouse.duckdb` (git-ignored)          | disposable: `just warehouse-rebuild` replays the outbox                            |

## Step 1: the outbox, written by a trigger

```sh
git switch --detach 1a0d634
uv run pytest -q          # RED: 8 failed, 138 passed
git switch --detach b64c063
uv run pytest -q          # GREEN: 146 passed
```

Read `apps/api/tests/test_outbox_sql.py` first. Eight tests: insert, update and delete each create one event; a rollback creates none (**the reason this pattern exists**); the payload carries sizes but never text; the event records who made the change; events from one transaction come out in statement order; and the API role cannot read, write or forge events. All eight fail with `relation "outbox_events" does not exist`, which is the right reason.

Then read `db/migrations/0004_outbox.sql`. Three things to understand:

- **`AFTER ... FOR EACH ROW` trigger.** It runs after the change succeeded, so a failed constraint emits nothing. It returns `NULL` because an AFTER trigger's return value is ignored.
- **`SECURITY DEFINER` + `SET search_path`.** The function runs with its owner's privileges, so `app_user` can _cause_ an event without being able to read or forge one. A fixed `search_path` is mandatory for such functions; without it a caller can shadow names and run their own code with the owner's rights.
- **Partial index** `outbox_unpublished_idx ... WHERE published_at IS NULL`. The worker only ever looks at unpublished rows, so the index stays small however big the published history grows.

The green commit also makes the shared test fixture and `just seed` truncate `outbox_events`, so counts in tests start from zero.

**Mutation checks.** Edit `db/migrations/0004_outbox.sql`, run `uv run pytest apps/api/tests/test_outbox_sql.py -q`, then `git checkout -- db/migrations/0004_outbox.sql`. (The test database is rebuilt from the migration files every run, so edits take effect at once.)

| #   | Edit                                                                                                 | Expected           |
| --- | ---------------------------------------------------------------------------------------------------- | ------------------ |
| 1.1 | in `CREATE TRIGGER`: `AFTER INSERT OR UPDATE OR DELETE` becomes `AFTER INSERT OR UPDATE`             | 2 failed, 6 passed |
| 1.2 | in the payload: `'title_length', length(d.title),` becomes `'title', d.title,`                       | 1 failed, 7 passed |
| 1.3 | delete the line `SECURITY DEFINER`                                                                   | 1 failed, 7 passed |
| 1.4 | replace `REVOKE ALL ON outbox_events FROM PUBLIC;` with `GRANT SELECT ON outbox_events TO app_user;` | 1 failed, 7 passed |
| 1.5 | `'actor_id',     public.app_user_id()` becomes `'actor_id',     NULL`                                | 1 failed, 7 passed |
| 1.6 | in `CREATE TRIGGER`: `AFTER` becomes `BEFORE`                                                        | 3 failed, 5 passed |

Why 1.3 matters: without `SECURITY DEFINER` the trigger runs as the API role, which has no right to insert into the outbox, so **every document write would fail**. Why 1.6 is instructive: a `BEFORE` row trigger that returns `NULL` tells Postgres to _skip the row_, so the document is never written at all.

## Step 2: the warehouse applies events (pure logic, no Postgres)

```sh
git switch --detach 05f4722
uv run pytest -q          # RED: 1 error (collection stops: No module named 'labwh.warehouse', or 'labwh' on a first run)
git switch --detach a937ba2
uv run pytest -q          # GREEN: 155 passed
```

Nine tests in `packages/warehouse/tests/test_warehouse_apply.py`, run against an in-memory DuckDB. The interesting ones:

- delivering the same events twice changes nothing (duplicates);
- an older event arriving late is ignored, and a late update cannot resurrect a deleted document (out of order);
- **all 24 arrival orders of four events end in one single state** (the property that matters most);
- a bad event rejects the whole batch (atomic apply).

Read `warehouse.py`. The heart is one statement: `INSERT ... ON CONFLICT (document_id) DO UPDATE SET ... WHERE excluded.last_event_id > dim_documents.last_event_id`. That `WHERE` is the whole ordering rule.

**Mutation checks.** Edit `packages/warehouse/src/labwh/warehouse.py`, run `uv run pytest packages/warehouse/tests/test_warehouse_apply.py -q`, then `git checkout -- packages/warehouse/src/labwh/warehouse.py`:

| #   | Edit                                                                              | Expected                |
| --- | --------------------------------------------------------------------------------- | ----------------------- |
| 2.1 | `WHERE excluded.last_event_id > dim_documents.last_event_id` becomes `WHERE true` | 3 failed, 6 passed      |
| 2.2 | the same `>` becomes `>=`                                                         | **9 passed (survives)** |
| 2.3 | remove ` ON CONFLICT DO NOTHING` from the `fact_events` insert                    | 1 failed, 8 passed      |
| 2.4 | `event.event_type == "document.deleted"` becomes `False`                          | 2 failed, 7 passed      |
| 2.5 | `if event.event_type not in EVENT_TYPES` becomes `if False`                       | 1 failed, 8 passed      |

2.2 survives and that is honest, not a gap: re-applying an event with the **same** id writes the same values, so `>` and `>=` are observably equivalent. The strictness only saves one redundant write.

## Step 3: the sync worker

```sh
git switch --detach c4778cb
uv run pytest -q          # RED: 1 error (No module named 'labwh.sync')
git switch --detach e012611
uv run pytest -q          # GREEN: 164 passed
```

Nine tests in `packages/warehouse/tests/test_sync.py`, against real Postgres because the behaviour under test _is_ Postgres locking and visibility:

- delivery marks events published; nothing to do returns 0; batch size and oldest-first order;
- **a failing warehouse loses nothing** (rows stay unpublished, the retry works);
- **redelivery after a crash is harmless** (the warehouse took the events but the outbox was not marked);
- **two workers never claim the same event** (the second skips locked rows instead of waiting);
- **an event that commits late is not skipped.** Transaction A takes the lower event id and commits last. This is the ordering trap from the ADR, reproduced with two real connections.
- claims follow event id, not physical row order (a test that inserts ids 30, 10, 20 and expects 10, 20 first).

Read `sync.py`. One run is one Postgres transaction: claim, apply, mark, commit. The docstring walks through each failure.

**Mutation checks.** Edit `packages/warehouse/src/labwh/sync.py`, run `uv run pytest packages/warehouse/tests/test_sync.py -q`, then `git checkout -- packages/warehouse/src/labwh/sync.py`. Edit the SQL inside `CLAIM_SQL`, not the docstring above it, which mentions the same words.

| #   | Edit                                                                                                                                                       | Expected                                      |
| --- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------- |
| 3.1 | in `CLAIM_SQL`: `FOR UPDATE SKIP LOCKED` becomes `FOR UPDATE`                                                                                              | **hangs**: press Ctrl-C after about 10 s      |
| 3.2 | in `CLAIM_SQL`: `WHERE published_at IS NULL` becomes `WHERE true`                                                                                          | **hangs** (the drain loop never ends): Ctrl-C |
| 3.3 | in the `UPDATE`: `WHERE id = ANY(%s)` becomes `WHERE published_at IS NULL`                                                                                 | 6 failed, 3 passed                            |
| 3.4 | in `CLAIM_SQL`: delete the line `ORDER BY id`                                                                                                              | 1 failed, 8 passed                            |
| 3.5 | `WHERE published_at IS NULL` becomes `WHERE published_at IS NULL AND id > (SELECT coalesce(max(id), 0) FROM outbox_events WHERE published_at IS NOT NULL)` | 1 failed, 8 passed                            |

3.1 hanging is the proof that `SKIP LOCKED` is doing real work: the second worker waits forever behind the first. 3.5 is the classic "last id seen" poller, and the late-commit test catches it: the slow transaction's event is lost for good. Mutation 3.4 survived in my first draft, because Postgres happened to return rows in id order; the physical-order test was added to kill it.

## Step 4: reports for a viewer, and the parity test

```sh
git switch --detach e51fa81
uv run pytest -q          # RED: 2 errors (Viewer and labwh.viewer do not exist)
git switch --detach 2ed300b
uv run pytest -q          # GREEN: 176 passed
```

Two test files. `test_reports.py` (in memory) checks the rule: you see a document if you own it or it is in one of your groups, deleted documents are gone, a stranger sees nothing, groups are listed largest first, events are counted per UTC day for visible documents only.

`test_parity.py` is the important one. The visibility rule now exists **twice**: as the RLS policy in `0001_init.sql` and as a SQL filter in the warehouse. Two copies of a security rule drift unless something compares them. This test loads the whole matrix through the real outbox, then for each of the five users asks Postgres (as `app_user`, under RLS) and the warehouse which documents are visible, and demands identical sets.

`load_viewer` (in `viewer.py`) reads the user's memberships **as app_user**, so Postgres decides which groups a user belongs to. The warehouse never touches the `memberships` table.

**Mutation checks.** Edit `packages/warehouse/src/labwh/warehouse.py`, run `uv run pytest packages/warehouse/tests/test_reports.py packages/warehouse/tests/test_parity.py -q`, then `git checkout -- packages/warehouse/src/labwh/warehouse.py`:

| #   | Edit                                                                                                            | Expected            |
| --- | --------------------------------------------------------------------------------------------------------------- | ------------------- |
| 4.1 | in `_VISIBLE`: delete `NOT d.deleted AND `                                                                      | 6 failed, 6 passed  |
| 4.2 | `d.owner_id = ? OR` becomes `(d.owner_id = ? AND false) OR`                                                     | 4 failed, 8 passed  |
| 4.3 | `list_contains(CAST(? AS UUID[]), d.group_id)` becomes `(list_contains(CAST(? AS UUID[]), d.group_id) OR true)` | 11 failed, 1 passed |
| 4.4 | `ORDER BY n DESC, d.group_id NULLS LAST` becomes `ORDER BY d.group_id NULLS LAST`                               | 1 failed, 11 passed |
| 4.5 | in `events_per_day`: `WHERE {_VISIBLE}` becomes `WHERE true`                                                    | 2 failed, 10 passed |

## Step 5: the command line

```sh
git switch --detach 9c92646
uv run pytest -q          # RED: 1 error (no module labwh.cli)
git switch --detach 99ed7ff
uv run pytest -q          # GREEN: 180 passed
git switch --detach 3ab6775
uv run pytest -q          # 182 passed (characterization tests, see below)
```

`python -m labwh sync` delivers pending events. `python -m labwh report --user alice` prints that user's view. Two roles on purpose: `sync` is infrastructure and connects as the admin role (the API role cannot touch the outbox); `report` looks the user up, loads the viewer **as app_user under RLS**, and asks the warehouse. An unknown user prints an error to stderr and nothing to stdout.

Mutation 5.1: in `cli.py` change `load_viewer(app, row[0])` to `load_viewer(admin, row[0])`. The admin role bypasses RLS, so it would return _every_ membership and carol would see the eng group. Expected: 1 failed, 4 passed in `test_warehouse_cli.py`. This is why "which connection did I use?" is a security question.

Commit `3ab6775` adds two **characterization tests** through the real HTTP API: create, patch and delete leave three events with the right actor, and a refused write (403) leaves none. They pass the moment they are written, which is the point: no API code knows about the outbox, so the guarantee holds for every writer, including ones added later. A test that passes immediately is fine when it is documenting behaviour you already built.

## Step 6: replay (the warehouse is disposable)

```sh
git switch --detach 6ed0113
uv run pytest -q          # RED: 1 failed, 182 passed
git switch feat/lab-03-events-olap
uv run pytest -q          # GREEN: 183 passed
```

After deleting the warehouse file, a plain `sync` delivers **0** events (published rows are not resent). `sync --replay` marks every event unpublished again first, so a fresh warehouse is rebuilt. That is safe only because the consumer is idempotent. It is also why ADR 0005 says pruning old outbox rows costs rebuildability.

Mutation 6.1: in `cli.py` replace the `UPDATE outbox_events SET published_at = NULL` statement with `SELECT 1`. Expected: 1 failed, 4 passed in `test_warehouse_cli.py`.

## Step 7: run it for real

Only Postgres is needed. The warehouse is a file.

```sh
git switch feat/lab-03-events-olap
just db-up
just migrate                    # expect: applied: 0004_outbox
just seed                       # truncates, then loads the matrix: 5 events appear in the outbox
```

Look at the outbox. `psql_lab` is just a shorthand for running `psql` inside the container. It is a function rather than a variable because zsh does not split a variable into words:

```sh
psql_lab() { docker compose -f infra/docker/compose.yaml exec -T postgres psql -U postgres -d labdb "$@"; }
psql_lab -c "SELECT id, event_type, left(aggregate_id::text, 8) AS doc, published_at IS NOT NULL AS published FROM outbox_events ORDER BY id"
```

Expect five `document.created` rows, `published` false on all of them. Now report before any sync, then deliver:

```sh
just warehouse-report alice     # error: no warehouse yet: run `just warehouse-sync` first
just warehouse-sync             # delivered 5 events
just warehouse-sync             # delivered 0 events
```

Ask as each user. Compare with the matrix at the top of `db/seed/matrix.sql`:

```sh
just warehouse-report alice     # eng 2, sales 1, (private) 1
just warehouse-report carol     # sales 1
just warehouse-report dave      # nothing (dave owns nothing and is in no group)
just warehouse-report erin      # eng 2 (a viewer can read, so a viewer's analytics include eng)
```

The `events per day` lines show the UTC date. Because the day boundary is UTC, a late evening in Denver already shows tomorrow's date. That is correct, and it is why the warehouse sets its time zone explicitly instead of trusting the machine.

**Prove atomicity by hand.** Open a transaction, insert a document, and roll back:

```sh
psql_lab -c "BEGIN; INSERT INTO documents (owner_id, title) VALUES ('dddddddd-dddd-4ddd-8ddd-dddddddddddd', 'ghost'); SELECT count(*) AS events_inside_tx FROM outbox_events; ROLLBACK;"
psql_lab -c "SELECT count(*) AS events_after_rollback FROM outbox_events"
```

Expect `events_inside_tx` 6, then `events_after_rollback` 5. The event existed only as long as the change did.

**Prove idempotence by hand.** Pretend the worker crashed before marking anything published, and deliver everything again:

```sh
psql_lab -c "UPDATE outbox_events SET published_at = NULL"
just warehouse-sync             # delivered 5 events (a second time)
just warehouse-report alice     # identical to before: nothing doubled
```

**Prove the warehouse is disposable:**

```sh
just warehouse-rebuild          # deletes .lab/warehouse.duckdb and replays: delivered 5 events
just warehouse-report carol     # same as before
```

**A change flows through.** Write through the real API path, then sync. In terminal 2 (the API needs a token; see Lab 02):

```sh
just idp-up                     # first time only
just api-dev                    # terminal 2
LAB_TOKEN=$(just token alice) uv run lab docs create "Q1 plan" --group eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee
just warehouse-sync             # delivered 1 events
just warehouse-report bob       # eng is now 3 for bob
```

Finally look at the file itself with DuckDB's own Python API, to see that it is just a database you can query:

```sh
uv run python -c "import duckdb; c = duckdb.connect('.lab/warehouse.duckdb', read_only=True); print(c.sql('SELECT event_type, count(*) FROM fact_events GROUP BY 1 ORDER BY 1'))"
```

### Troubleshooting

- **`relation "outbox_events" does not exist`:** run `just migrate`.
- **`Could not set lock on file ... .duckdb`:** another process has the file open for writing. DuckDB allows one writer. Stop the other `labwh` process (or your Python shell) first. Read-only connections can share when no writer is active.
- **An error about the database storage version:** an older DuckDB opened a file written by 2.x. Run `uv sync --all-packages`, or delete the file and `just warehouse-rebuild`.
- **`service "postgres" is not running`, or `just` and `docker` disagree about the database:** you may have two Docker engines (for example Docker Desktop and Colima). Run `docker context ls`. The `docker` CLI uses the context marked `*`, but `just migrate`, `just seed` and the tests connect through the host port, which is served by whichever engine published it first. Pick one engine for this repo with `docker context use <name>`, run `docker compose -f infra/docker/compose.yaml ps`, and make sure the container you see is the one holding your data. Check with `psql_lab -c "\\dt"` or a direct query through port 47102.
- **`just seed` and the warehouse disagree:** `seed` truncates documents and the outbox, and `TRUNCATE` fires no row triggers, so no `deleted` events exist for what was wiped. After a seed run `just warehouse-rebuild`.
- **A mutation run hangs (3.1, 3.2):** that is the expected result. Press Ctrl-C, then `git checkout -- <file>`.

## Complexity

- **Trigger:** O(1) extra work per changed row: one indexed insert into the outbox. Space O(1) per event (at most 4 KB by the table constraint). Write amplification is real: every document write becomes two writes.
- **Claim query:** with the partial index, O(log U + B) for U unpublished rows and batch size B, independent of how many published rows exist. Without that index it would be O(N) over the whole outbox on every poll.
- **Apply:** O(B log N) for a batch of B events (each a primary-key probe) at lab scale. For bulk loads use DuckDB's Appender or a staged table and one set-based statement; do that after measuring, not before.
- **Reports:** a columnar scan of only the columns the query touches: O(N) in documents for `documents_per_group`, a hash join O(F + N) for `events_per_day` over F facts. DuckDB processes columns in vectors of about two thousand values, so the constant is small.
- **Memory:** the claim holds one batch in memory, O(B). The warehouse file grows O(F + N). Outbox growth is unbounded until you prune published rows.
- **Latency:** delivery lag is bounded by how often you run `sync`. Polling every second gives a median lag of about half a second; shortening the interval trades latency for many nearly empty index probes.

## Data structures, algorithms and patterns used

- **Data structures:** B-tree primary keys and a partial index (Postgres), DuckDB's columnar storage and adaptive radix tree index for the primary key, a sorted-by-id batch, a frozenset of group ids in the Viewer, a tombstone row.
- **Algorithms:** idempotent upsert with a monotonic version (last write wins), queue claiming with row locks and skipping, hash join and group-by for the reports, permutation testing (all 24 orders) to prove order independence.
- **Patterns:** transactional outbox, idempotent consumer, competing consumers, tombstone, fact/dimension split, ports-and-adapters in miniature (the `Sink` protocol lets the worker be tested with a broken warehouse), parity testing of a duplicated rule.

## Must, and not necessary

**Must:**

- Write the event in the same transaction as the change, ideally where no application code can forget it (a trigger).
- Make the consumer idempotent and tolerant of out-of-order delivery. At-least-once is the best you can get.
- Never advance a "last id seen" watermark over a sequence you do not control. Claim by state, not by position.
- Keep sensitive text out of events and the warehouse. What is not copied cannot leak.
- Re-apply access rules in the warehouse and **test** them against the source of truth.
- Pin the DuckDB major version; 2.0 changed its file format.

**Not necessary yet:**

- Kafka, Redpanda, Debezium or a schema registry. One consumer, one machine, a few events per second. Polling is correct and one page of operations.
- ClickHouse. The tipping points are data that does not fit one machine or many concurrent dashboards.
- A separate events service. A trigger and a worker are enough.
- Outbox pruning, partitioning and dead-letter handling. Real once volume is real; see the stretch exercises.
- Exactly-once delivery machinery. Idempotence gives the same result for less.

**Better or existing solutions to know about:**

- **Debezium** (Apache 2.0) reads the Postgres write-ahead log and publishes the outbox table to Kafka with roughly 50 to 200 ms of lag (one author's estimate) and no polling. It is the right upgrade when several consumers need the events or lag must drop below a second, and it keeps the same outbox table, so only the transport changes. It needs Kafka Connect and Kafka to run and watch.
- **Postgres logical replication** straight to a subscriber is an option when the consumer is another Postgres.
- **`LISTEN/NOTIFY`** as a wake-up so the worker syncs immediately instead of on a timer. It is not durable, so keep the polling as the source of truth.
- **Redpanda** is Kafka-compatible and source-available (Business Source License). **Apache Kafka** itself is Apache 2.0. Check the licence against how you plan to run it.
- **ClickHouse** or **Parquet on object storage with Iceberg or Delta** when one machine is not enough.
- **dbt** to manage warehouse transformations as versioned SQL, once there are many.
- **A transactional-outbox library** (for example `pg-transactional-outbox`) when you do not want to own the worker. Writing it once by hand, as here, is how you learn what those libraries must get right.

## Optional stretch exercises

1. **Prune the outbox.** Add a migration that lets the admin delete rows published more than seven days ago. Decide in writing what that does to `warehouse-rebuild`, and what a nightly snapshot of `documents` would add.
2. **`LISTEN/NOTIFY` wake-up.** Have the trigger call `pg_notify('outbox', '')` and make `sync --follow` wait for it, with a 5 second fallback poll. Prove with a test that a lost notification only delays delivery.
3. **Dead letters.** Make `apply` reject one poisoned event without blocking the rest. Where do you park it, and who looks?
4. **Pagination index (from Lab 01).** Add a `(created_at DESC, id DESC)` index in migration `0005` and use `EXPLAIN` to show the plan change.
5. **Event ids in the claim index.** Run `EXPLAIN (ANALYZE)` on `CLAIM_SQL` with 100000 published and 10 unpublished rows, then drop `outbox_unpublished_idx` and compare. This is the Big O claim made visible.
6. **A real second consumer.** Write a tiny worker that counts events per actor into a separate DuckDB file, using `published_at` columns per consumer instead of one. This is the moment a broker starts to pay for itself.

## Report back

Paste: the red and green counts for each of steps 1 to 6 (and 183 at the tip), any mutation result that differs from the tables above, the outputs of `just warehouse-report` for alice, carol, dave and erin, the `events_inside_tx` and `events_after_rollback` numbers, the output after the idempotence demo, and anything from Troubleshooting you hit.
