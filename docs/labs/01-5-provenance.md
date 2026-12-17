# Lab 01.5: provenance of development

**Goal.** Answer "who or what changed this, under which task, and who approved it?" from data you own, not from memory. This lab builds the first slice: an append-only provenance log in Postgres, two API routes, two CLI commands, and a commit hook that gives every commit a `Trace-ID`.

**Why now.** Lab 01 gave you an API, a database and a CLI. Anything that changes the code from here on (you, an agent, a bot) needs a trail. This is cheap to add now and painful to retrofit.

## Before you start

```sh
git checkout main && git pull
just db-up && just migrate && just test       # 63 passed
git fetch origin feat/provenance
```

The branch `feat/provenance` holds ten commits, a **red** commit (tests only) followed by a **green** commit (the smallest change that passes), five times. You walk through them one at a time with `git switch --detach <sha>`. At the end `git switch main` returns you. Nothing here edits your `main`.

## Concepts

- **Append-only log.** Rows are only ever added. Here that is enforced by privileges, not by convention: the API role `app_user` has `SELECT` and `INSERT` on the table and nothing else. An `UPDATE` or `DELETE` is refused by Postgres, whatever the application code says.
- **Trace id.** One id (`trc_20261212_a1b2c3`) shared by every event in one piece of work: the agent run, its commits, the PR, the review, the CI run, the deploy. Query by it and you get the story.
- **The actor is the authenticated caller, never the payload.** A client cannot say "this event was recorded by bob". The API fills `actor_id` from the session, the database policy re-checks it, and a request body containing `actor_id` is a 422.
- **Git author and committer are descriptive only.** Anyone can run `git commit --author="Someone Else"`. They are stored in the payload for reading, never used to decide anything.
- **Trailers.** `git` has a native notion of `Key: value` lines at the end of a commit message. We use `Trace-ID:` and `Task-ID:`.

## Design

| Piece                                 | Where                                       | Decision                                                                   |
| ------------------------------------- | ------------------------------------------- | -------------------------------------------------------------------------- |
| Table `provenance_events`             | `db/migrations/0003_provenance.sql`         | `trace_id` and SHA formats enforced by `CHECK`, payload capped at 8 KiB    |
| Immutability                          | same file                                   | `GRANT SELECT, INSERT` only                                                |
| Read policy                           | same file                                   | any signed-in user reads (provenance is for review, not secrecy)           |
| Write policy                          | same file                                   | `WITH CHECK (actor_id = (SELECT app_user_id()))`                           |
| `POST /provenance`, `GET /provenance` | `apps/api/src/labapi/main.py`               | `GET` requires `trace_id`, oldest first, `limit` up to 500                 |
| Trailer parser                        | `packages/cli/src/labcli/provenance.py`     | pure function, no git, no network                                          |
| `lab provenance record-commit`        | `packages/cli/src/labcli/main.py`           | reads the commit with `git log`, refuses a commit with no `Trace-ID`       |
| `lab provenance trace`                | same                                        | timeline, or `--json`                                                      |
| Hook                                  | `scripts/stamp-trace-id.sh`, `lefthook.yml` | adds `Trace-ID` if missing, `LAB_TRACE_ID` pins one id across many commits |

## Step 1: the table and its privileges

```sh
git switch --detach 7318a1e
uv run pytest -q          # RED: 5 failed, 63 passed, 4 errors
```

The 4 errors are tests whose fixture inserts an event: the table does not exist yet.

```sh
git switch --detach 613438c
uv run pytest -q          # GREEN: 72 passed
```

Read `db/migrations/0003_provenance.sql` and `apps/api/tests/test_provenance_sql.py` side by side. Note the policy calls `(SELECT app_user_id())` and not `app_user_id()` bare: wrapped in a subselect Postgres evaluates it once per statement instead of once per row.

**Mutation checks** (prove the tests would notice a broken guarantee):

```sh
printf '\nGRANT UPDATE ON provenance_events TO app_user;\n' >> db/migrations/0003_provenance.sql
uv run pytest apps/api/tests/test_provenance_sql.py -q     # 1 failed (test_update_is_denied), 8 passed
git checkout -- db/migrations/0003_provenance.sql

sed -i '' 's/WITH CHECK (actor_id = (SELECT app_user_id()))/WITH CHECK (true)/' db/migrations/0003_provenance.sql   # macOS sed
uv run pytest apps/api/tests/test_provenance_sql.py -q     # 1 failed (test_cannot_record_an_event_as_someone_else), 8 passed
git checkout -- db/migrations/0003_provenance.sql
```

## Step 2: the API routes

```sh
git switch --detach f595f77
uv run pytest -q          # RED: 7 failed, 72 passed
git switch --detach b6d8220
uv run pytest -q          # GREEN: 79 passed
```

This commit also changes `packages/contracts/openapi.json` and the generated client. That is the contracts-first loop from Lab 01: if you change the routes and forget `just contract`, the drift test fails, which is exactly what stops a silent break.

Things to notice in `models.py`: `ProvenanceEventCreate` has `extra="forbid"`, so there is no field a client could use to name another actor. The regex patterns repeat the database `CHECK`s on purpose: the API gives a readable 422, the database stays the last line of defence.

## Step 3: the trailer parser (pure logic)

```sh
git switch --detach d7f2b4b
uv run pytest -q          # RED: 1 error (collection stops: labcli.provenance does not exist)
git switch --detach 3393cc4
uv run pytest -q          # GREEN: 85 passed
```

Mutation check. Change the inner `return {}` in `parse_trailers` to `continue`:

```sh
uv run pytest packages/cli/tests/test_trailers.py -q   # 1 failed (test_a_mixed_last_paragraph_is_not_a_trailer_block)
git checkout -- packages/cli/src/labcli/provenance.py
```

The first version of that test passed even with the mutation, because its "mixed" paragraph had no valid trailer line, so the result was `{}` for the wrong reason. A test that cannot fail proves nothing; the fix was to put a real `Trace-ID:` line next to a prose line.

## Step 4: the CLI commands

```sh
git switch --detach 34337c0
uv run pytest -q          # RED: 4 failed, 85 passed
git switch --detach 37eec34
uv run pytest -q          # GREEN: 89 passed
```

The tests build a real throwaway git repo with `git init` in a temp directory, so they exercise the real `git log` call, not a mock.

## Step 5: stamping every commit

```sh
git switch --detach bb03620
uv run pytest -q          # RED: 5 failed, 89 passed
git switch --detach 7a6421f
uv run pytest -q          # GREEN: 94 passed
```

Mutation check: replace the `if git interpret-trailers ... ; then` line in `scripts/stamp-trace-id.sh` with `if false; then`:

```sh
uv run pytest packages/cli/tests/test_stamp_trace.py -q   # 2 failed (keeps existing, idempotent), 3 passed
git checkout -- scripts/stamp-trace-id.sh
```

## Step 6: run it for real

```sh
git switch --detach 7a6421f
just db-up && just migrate && just seed       # applied: 0003_provenance
lefthook install                              # activates the new commit-msg hook
just api-dev                                  # leave running, new terminal for the rest

export LAB_USER_ID=aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa    # alice
export LAB_TRACE_ID=trc_20261212_demo
mkdir /tmp/prov-demo && cd /tmp/prov-demo && git init -q -b main
# the demo repo is a separate repository, so it needs its own hook (lefthook only covers the lab repo)
printf '#!/bin/sh\nexec bash <path-to-lab>/scripts/stamp-trace-id.sh "$1"\n' > .git/hooks/commit-msg
chmod +x .git/hooks/commit-msg
echo a > f && git add f && git commit -qm "feat: first"
echo b > f && git commit -qam "feat: second

Task-ID: ENG-482"
git log --format='%h %B'                      # both commits now end in Trace-ID: trc_20261212_demo
```

Replace `<path-to-lab>` with your clone's absolute path. Timestamps are printed in UTC.

```sh
cd <path-to-lab>
uv run lab provenance record-commit HEAD~1 --repo /tmp/prov-demo
uv run lab provenance record-commit HEAD   --repo /tmp/prov-demo
uv run lab provenance trace trc_20261212_demo
```

Expected: two `commit` lines, the second with `ENG-482`, both `by aaaaaaaa-...`. Then check the guarantees:

```sh
LAB_USER_ID=bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb uv run lab provenance trace trc_20261212_demo   # bob can read alice's trace
PGPASSWORD=app_user psql -h 127.0.0.1 -p 55432 -U app_user labdb -c "UPDATE provenance_events SET kind='deployed'"
# ERROR: permission denied for table provenance_events
```

## Complexity

- **Write**: one row insert, O(log E) for the index maintenance (E = number of events).
- **Read a trace**: index `(trace_id, occurred_at, id)` serves both the filter and the sort, so O(log E + k) for k events in the trace, with no separate sort step.
- **`head_sha` lookup**: a partial index (only rows that have a SHA) keeps it small.
- **Parser**: O(L) in the message length. **Hook**: one `git interpret-trailers` call, effectively constant.
- **Space**: payload is capped at 8 KiB per event, so worst-case storage is bounded per row.

## Must, and not necessary

**Must:**

- Fill the actor from the authenticated session, never from the request body.
- Treat git author and committer as descriptive text only.
- Enforce append-only with privileges (a client with `UPDATE` can rewrite history regardless of what the app does).

**Not necessary yet:**

- Tamper evidence (a hash chain where each row stores the hash of the previous one). Privileges stop the application role from editing history; they do not stop a database admin. Add the chain when someone other than you reads this log for audit. Optional stretch exercise below.
- A Trace-ID per request. This lab traces _development_ work. Request tracing belongs to OpenTelemetry in Lab 07.
- A `(created_at DESC, id DESC)` index for pagination, and the corrected viewer 403 message: both noted as follow-ups, neither blocks this lab.

**Better or existing solutions you should know about (use them when this outgrows a lab):**

- **SLSA and in-toto attestations**: a standard format for "this artifact was built from this source by this builder". Your `ci_passed`, `deployed` and `pr_opened` events map onto it.
- **GitHub artifact attestations** and **sigstore `gitsign`**: signed provenance and keyless signed commits. A `Trace-ID` trailer says which work a commit belongs to; a signature says who really made it. They are complementary, and signing is the real answer to "git author can be forged".
- **OpenTelemetry**: the standard for request and response traces. Reuse its trace-id idea when Lab 07 arrives; do not invent a second system.

The table here is intentionally small and local so you can see every moving part. Expect to replace the storage and keep the contract (trace id, actor, SHAs, kind).

## Optional stretch exercises

1. **Hash chain.** Add `prev_hash` and `row_hash` columns, compute `row_hash = sha256(prev_hash || canonical row)` in the insert, and write a test that detects an edited row. Mutation: edit a row as the superuser and confirm verification fails.
2. **Explain it.** `EXPLAIN` the trace query with a few thousand rows inserted and confirm it uses `provenance_trace_idx` and has no sort node.
3. **More kinds.** Record a `pr_opened` event from a script that calls the API (`gh pr view` supplies the number). Keep the PR number in the payload, not a new column, until a second consumer needs it.

## Report back

Paste: the red and green counts for each of the five steps, the output of the two `trace` commands in step 6, the `permission denied` line, and anything that surprised you.
