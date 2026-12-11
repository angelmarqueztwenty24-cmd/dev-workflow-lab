# Lab 01: contracts-first walking skeleton

Goal: one thin slice through every layer, with authorization enforced by the database and a CLI that proves the API works before any UI exists.

```
lab CLI -> generated client -> FastAPI -> Postgres (RLS)
                 ^
        openapi.json (committed contract)
```

## Concepts

### 1. Row-level security is the source of truth

The API is not trusted to filter rows. Postgres decides what each user can see and change.

- `ENABLE` plus `FORCE ROW LEVEL SECURITY` on `documents` and `memberships`. FORCE makes policies apply to the table owner too. In this repo the owner is a superuser, which bypasses RLS regardless, so FORCE is a second layer, not the main protection. The main protection is that the API connects as a non-owner role (exercise 1 shows this).
- The API connects as `app_user`: not the owner, not superuser, not `BYPASSRLS`. Superusers always bypass RLS, so a test asserts `app_user` is none of those.
- Identity is set per transaction: `set_config('app.user_id', <uuid>, true)`. The `true` makes it transaction-local, so a pooled connection cannot carry one user's identity to the next request.
- `app_user_id()` returns NULL when nothing is set. Every policy compares against it, so no identity means no rows. It fails closed.
- Policies call `(SELECT app_user_id())`. Wrapping it in a subselect lets the planner evaluate it once per statement instead of once per row.
- Column-level `GRANT UPDATE (title, body, group_id, updated_at)`: `owner_id` cannot change even for the owner.

### 2. 403 versus 404

If a document is invisible to you the API says 404, so existence does not leak. If you can see it but cannot change it (a group member editing someone else's document) it says 403. After a zero-row UPDATE or DELETE the API re-checks visibility to choose.

### 3. Contract first, with a drift test

FastAPI generates `openapi.json` from code. We commit it. `test_contract.py` fails if the committed file differs from what the code serves. `just contract` regenerates it. Error responses (401/403/404) are declared so the generated client parses them into `ErrorDetail`.

### 4. Generated client, thin CLI

`just gen-client` produces `labcli/_client`. The CLI contains no HTTP code. Change the API, regenerate, and mypy shows which commands break.

### 5. Test against real Postgres

Mocking the database would test nothing about RLS. The `labapi.testing` plugin creates a throwaway `labtest` database, applies migrations, and reseeds the users matrix before every test.

## The users matrix

| User  | Groups     | Can see                                         |
| ----- | ---------- | ----------------------------------------------- |
| alice | eng, sales | Alice draft, Eng retro, Eng roadmap, Sales plan |
| bob   | eng        | Bob notes, Eng retro, Eng roadmap               |
| carol | sales      | Sales plan                                      |
| dave  | none       | nothing                                         |

The same table drives the SQL tests, the API tests, and the CLI BDD scenarios.

## Complexity notes

| Operation                  | Time          | Space | Why                                                                                      |
| -------------------------- | ------------- | ----- | ---------------------------------------------------------------------------------------- |
| Policy membership check    | O(log M)      | O(1)  | The composite primary key on `memberships` serves the `EXISTS` lookup as an index probe. |
| List documents (`LIMIT n`) | O(n) returned | O(n)  | Offset pagination re-scans skipped rows; keyset pagination is the future upgrade.        |
| Migration runner           | O(F) files    | O(F)  | Reads the directory once and compares to `schema_migrations`. A teaching runner.         |
| Identity set               | O(1)          | O(1)  | One `set_config` per transaction.                                                        |

## Must versus not necessary

- **Must:** RLS with FORCE, a non-privileged app role, transaction-local identity, tests on a real database.
- **Not necessary:** the migration runner (use dbmate, Atlas, or Alembic for real work), Typer (any CLI library works), openapi-python-client (other generators exist), psycopg over SQLAlchemy.
- **Lab-only, replaced in Lab 02:** the `X-User-Id` header. Never ship it. Lab 02 swaps it for OIDC tokens from a real identity provider.

## Exercises

1. In `db/migrations/0001_init.sql` remove `FORCE ROW LEVEL SECURITY` from `documents`. Which test fails? (None. Work out why.) Then disable RLS entirely and count the failures.
2. Change a policy to omit `WITH CHECK` on insert. Which test catches it?
3. Add a `docs search` command TDD-style: write the `.feature` scenario first, watch it fail, then implement. (Honest note: Lab 01's tests were written after the code. Do this one the other way round.)
4. Replace offset-style `limit` with keyset pagination (`created_at, id`).
5. Add a `viewer` role to `memberships` that can read but not write.

Step-by-step walkthroughs with exact commands and expected results are in [01-exercises.md](01-exercises.md).

## Not run here

Docker Compose, `mise install`, the GitHub Actions workflow, and Renovate were written but not executed in the authoring sandbox (no Docker). The Python tests ran against a locally started Postgres 16. Your report on `just db-up` and CI is real signal.

## Report back

- Did `just db-up && just migrate && just seed` work?
- Did `just test` pass (63 Python tests plus the node test)?
- Did the first CI run on the PR pass?
- Which exercise did you try, and what surprised you?
