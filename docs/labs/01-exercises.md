# Lab 01 exercises

Each exercise is one branch, one loop: **red** (a failing test), **green** (the smallest change), **check** (`just ci`), then a pull request. Exercises 1 to 3 are done and are recorded here with the results you should see. Exercises 4 and 5 are next.

## Ground rules

- One branch per exercise: `git checkout main && git pull && git checkout -b <name>`.
- Start every exercise from a green `main`: `just db-up && just test` shows all tests passing.
- Undo an experiment with `git checkout -- <file>`, or throw the branch away with `git checkout main && git branch -D <name>`.
- The tests build a throwaway `labtest` database from `db/migrations/` on every run, so editing migrations during an exercise never touches your real `labdb`.
- Commit messages are conventional: `feat:`, `fix:`, `docs:`, `test:`.

## Exercise 1: what does `FORCE ROW LEVEL SECURITY` do? (done)

```sh
sed -i '' '/documents FORCE ROW LEVEL SECURITY/d' db/migrations/0001_init.sql   # macOS sed
uv run pytest apps/api/tests/test_rls_sql.py -q                                  # 14 passed
git checkout -- db/migrations/0001_init.sql
sed -i '' 's/documents ENABLE ROW LEVEL SECURITY/documents DISABLE ROW LEVEL SECURITY/' db/migrations/0001_init.sql
uv run pytest apps/api/tests/test_rls_sql.py -q                                  # 11 failed, 3 passed
git checkout -- db/migrations/0001_init.sql
```

Removing FORCE fails nothing. `postgres` (a superuser) owns the tables and superusers always bypass RLS, while the API connects as `app_user`, which owns nothing, so ordinary RLS already applies to it. FORCE only matters if a non-superuser role owns the tables and the application connects as that owner. What protects you is the non-owner application role (ADR 0001). FORCE is a second layer.

## Exercise 2: weaken the insert policy (done)

In `documents_insert`, replace the `WITH CHECK ( ... )` block with `WITH CHECK (true);` and run `uv run pytest apps/api/tests -q`: **3 failed**. Keep only `owner_id = (SELECT app_user_id())` and drop the group check: **2 failed**, while `test_cannot_move_a_document_into_a_foreign_group` still passes, because moving is governed by the separate `documents_update` policy. One rule can live in two policies, so test each.

## Exercise 3: search, test first (done, PR #2)

`GET /documents?q=` and `lab docs list --query`. Lessons: a scenario that passes while the command is erroring proves nothing (add `Then the command succeeds`), and the contract drift test stops an API change reaching clients silently.

## Exercise 4: keyset pagination

**Problem.** `docs list` returns at most `limit` rows and offers no way to reach the rest.

**Why not `OFFSET`?** `OFFSET n` makes Postgres produce and discard n rows, so page k costs O(k x page size), and rows inserted between requests shift the pages (items repeat or vanish). **Keyset** pagination remembers the position instead: "rows after (created_at, id) of the last row you saw". With a matching index it costs O(log N + page size) per page, and the pages stay stable.

**Design.**

- Sort by `created_at DESC, id DESC`. Both columns descend, so a single row comparison `(created_at, id) < (cursor_created_at, cursor_id)` means "after".
- `id` is the tie-breaker. The seed inserts all documents in one statement, so they share a `created_at`, and without the tie-breaker rows would be skipped or repeated.
- Fetch `limit + 1` rows. The extra row only tells us whether a next page exists.
- The cursor is opaque (base64 of `created_at|id`). Clients must not parse it.
- RLS still filters first, so a cursor never reveals rows you cannot see.
- This is a **breaking contract change**: the response goes from a list to `{items, next_cursor}`. That is deliberate, so you see how a contract change travels through the tests, the contract, the generated client and the CLI.

```sh
git checkout main && git pull && git checkout -b feat/keyset-pagination
just db-up && just test       # green baseline
```

### Step 1: red. Write the scenarios first

Append to `packages/cli/tests/features/documents.feature`:

```gherkin

  Scenario: Paging walks through every visible document exactly once
    When alice lists documents with a page size of 3
    Then the command succeeds
    And the output lists exactly "Alice draft, Eng retro, Sales plan"
    And the output offers a next page
    When alice asks for the next page
    Then the command succeeds
    And the output lists exactly "Eng roadmap"
    And the output offers no next page

  Scenario: A page size that fits everything has no next page
    When dave lists documents with a page size of 3
    Then the command succeeds
    And the output offers no next page

  Scenario: A garbled cursor is rejected
    When alice lists documents after the cursor "not-a-cursor"
    Then the command fails with "HTTP 400"
```

In `packages/cli/tests/test_documents_bdd.py`, add two fields to the `Ctx` dataclass:

```python
    user: str = ""
    page_size: int = 50
```

and add these steps above the `gets document` step:

```python
def _cursor_in(result: Result) -> str | None:
    found = re.search(r"^next: (\S+)$", result.output, re.M)
    return found.group(1) if found else None


@when(parsers.parse("{user} lists documents with a page size of {size:d}"))
def _first_page(ctx: Ctx, run_as: Callable[..., Result], user: str, size: int) -> None:
    ctx.user, ctx.page_size = user, size
    ctx.result = run_as(user, "docs", "list", "--limit", str(size))


@when("alice asks for the next page")
def _next_page(ctx: Ctx, run_as: Callable[..., Result]) -> None:
    assert ctx.result is not None
    cursor = _cursor_in(ctx.result)
    assert cursor, ctx.result.output
    ctx.result = run_as(ctx.user, "docs", "list", "--limit", str(ctx.page_size), "--after", cursor)


@when(parsers.parse('{user} lists documents after the cursor "{cursor}"'))
def _bad_cursor(ctx: Ctx, run_as: Callable[..., Result], user: str, cursor: str) -> None:
    ctx.result = run_as(user, "docs", "list", "--after", cursor)


@then("the output offers a next page")
def _has_next(ctx: Ctx) -> None:
    assert ctx.result is not None
    assert _cursor_in(ctx.result), ctx.result.output


@then("the output offers no next page")
def _no_next(ctx: Ctx) -> None:
    assert ctx.result is not None
    assert _cursor_in(ctx.result) is None, ctx.result.output
```

Check:

```sh
just py-fix
uv run pytest packages/cli/tests -q     # expect: 2 failed, 25 passed
```

The two failures are the paging and garbled-cursor scenarios. "No next page" for dave already passes. It is a regression guard, not a red test.

### Step 2: the API

In `apps/api/src/labapi/models.py`, add above `DocumentCreate`:

```python
class DocumentPage(BaseModel):
    """One page of results. next_cursor is None on the last page."""

    items: list[Document]
    next_cursor: str | None = None
```

In `apps/api/src/labapi/main.py`: add `import base64` at the top, `from datetime import datetime` after the `contextlib` import, add `DocumentPage` to the `.models` import, and add this next to the other declared errors:

```python
_BAD_REQUEST = _error(400, "Malformed cursor")
```

Then replace the whole `list_documents` function (decorator included) with:

```python
def _encode_cursor(doc: Document) -> str:
    """An opaque token for "everything after this document". Clients must not parse it."""
    raw = f"{doc.created_at.isoformat()}|{doc.id}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        text = base64.urlsafe_b64decode(cursor.encode()).decode()
        created_at, doc_id = text.split("|")
        return datetime.fromisoformat(created_at), UUID(doc_id)
    except ValueError as exc:  # bad base64, bad utf-8, wrong shape, bad date and bad uuid
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Malformed cursor") from exc


@router.get(
    "/documents",
    response_model=DocumentPage,
    tags=["documents"],
    responses={**_UNAUTHORIZED, **_BAD_REQUEST},
)
def list_documents(
    session: CurrentSession,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    q: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    after: Annotated[str | None, Query(max_length=200)] = None,
) -> DocumentPage:
    # Keyset pagination: "give me the rows after (created_at, id) of the last row you saw".
    # Both columns sort DESC, so one row-value comparison describes "after" exactly, and id
    # breaks ties between rows created in the same instant. We ask for limit + 1 rows: the
    # extra row only tells us whether another page exists.
    cursor_at, cursor_id = _decode_cursor(after) if after else (None, None)
    with session.transaction() as conn:
        rows = conn.execute(
            f"SELECT {DOCUMENT_COLUMNS} FROM documents "
            "WHERE (%(q)s::text IS NULL OR position(lower(%(q)s) in lower(title)) > 0) "
            "AND (%(at)s::timestamptz IS NULL "
            "     OR (created_at, id) < (%(at)s::timestamptz, %(cid)s::uuid)) "
            "ORDER BY created_at DESC, id DESC LIMIT %(limit)s",
            {"q": q, "at": cursor_at, "cid": cursor_id, "limit": limit + 1},
        ).fetchall()
    docs = [Document.model_validate(r) for r in rows[:limit]]
    more = len(rows) > limit
    return DocumentPage(items=docs, next_cursor=_encode_cursor(docs[-1]) if more else None)
```

Check. These failures are the point of the exercise:

```sh
just py-fix
uv run pytest apps/api/tests -q
```

Expect **3 failed**: `test_list_only_returns_visible_documents` and `test_pooled_connection_never_leaks_identity` (they read the response as a list) and `test_committed_contract_matches_the_code` (the contract is stale).

### Step 3: fix the tests, add new ones

In `apps/api/tests/test_api.py` read `.json()["items"]` in the three places that call `GET /documents` and parse the result (the carol visibility test and the two lines in the pooled-connection test). Then append:

```python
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
```

Check, then regenerate the contract and the client:

```sh
just py-fix
uv run pytest apps/api/tests -q     # 1 failed: only the contract drift test
just contract
just gen-client
git diff --stat packages/contracts packages/cli/src/labcli/_client
uv run pytest apps/api/tests -q     # 31 passed
```

### Step 4: the CLI

In `packages/cli/src/labcli/main.py`: add `DocumentPage` to the `._client.models` import, add this option to `docs_list` after `query`:

```python
    after: Annotated[
        str | None, typer.Option("--after", help="Cursor from a previous page's `next:` line.")
    ] = None,
```

and replace the body from the API call to the end of the function with:

```python
    response = list_documents.sync_detailed(
        client=_client(ctx),
        limit=limit,
        q=query if query else UNSET,
        after=after if after else UNSET,
    )
    page = response.parsed
    if int(response.status_code) != 200 or not isinstance(page, DocumentPage):
        _fail(response)
    if state.as_json:
        typer.echo(json.dumps(page.to_dict(), indent=2))
    else:
        for doc in page.items:
            _print_document(state, doc)
        if isinstance(page.next_cursor, str):
            typer.echo(f"next: {page.next_cursor}")
```

### Step 5: green and a manual run

```sh
just py-fix
just ci                       # expect: 58 passed, ruff and mypy clean
just api-dev                  # terminal A
export LAB_USER_ID=aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa   # terminal B
uv run lab docs list --limit 3          # 3 documents, then a "next: ..." line
uv run lab docs list --limit 3 --after <paste the cursor>   # the last document, no "next:"
uv run lab docs list --after nonsense   # Error: HTTP 400 - Malformed cursor
```

### Step 6: prove the tie-breaker matters (mutation check)

In `list_documents`, temporarily change the cursor condition to `OR created_at < %(at)s::timestamptz)` (dropping the `id` part), then run `uv run pytest apps/api/tests/test_api.py packages/cli/tests -q`. Expect **2 failed**: the API paging test and the CLI paging scenario. Documents sharing a timestamp get skipped. Restore your code and `just ci` is green again.

### Complexity

| Operation                                        | Time         | Space |
| ------------------------------------------------ | ------------ | ----- |
| Page of size k (with a `(created_at, id)` index) | O(log N + k) | O(k)  |
| Page of size k at depth p, using OFFSET          | O(p x k + k) | O(k)  |
| Cursor encode and decode                         | O(1)         | O(1)  |

Without an index on `(created_at DESC, id DESC)` Postgres sorts the rows RLS lets you see, so a page costs O(V log V) for V visible rows. At lab scale that is invisible. Adding the index is a follow-up migration. RLS filtering interacts with index use, so check with `EXPLAIN` before trusting it.

### Must versus not necessary

- **Must:** a unique tie-breaker in the sort, and the same order in the `ORDER BY` and the cursor comparison.
- **Not necessary:** an opaque base64 cursor (a plain query parameter works, opaque tokens just let you change the format later), and the `limit + 1` trick (a `COUNT` also works but costs a second query).

### Commit and PR

```sh
git add -A
git commit -m "feat: keyset pagination for documents (breaking: list response is now a page)"
git push -u origin feat/keyset-pagination
```

Open the PR (the template fills in), wait for the `ci` check, and **Squash and merge**.

## Exercise 5: a read-only `viewer` role

**Problem.** Group membership today means full write access to the group. You want members who can read the group's documents but cannot create documents in it or share their own documents into it.

**Design.**

- A new migration `0002`, not an edit to `0001`. A migration that has been applied is history, and `just migrate` only runs files it has not seen.
- `memberships.role` is `'member'` (default) or `'viewer'`. The existing rows become members automatically.
- `documents_select` already asks only "are you in the group?", so viewers can read with no change.
- The write policies get `AND m.role = 'member'`. Postgres cannot edit a policy in place, so each is dropped and recreated.
- A new user, **erin**, joins the matrix as a viewer of eng.

```sh
git checkout main && git pull && git checkout -b feat/viewer-role
just db-up && just test       # green baseline
```

### Step 1: schema only, no behaviour change

Create `db/migrations/0002_viewer_role.sql`:

```sql
-- Lab 01, exercise 5: a read-only "viewer" role inside a group.
-- A migration that has been applied is history: never edit 0001, add 0002.

ALTER TABLE memberships
  ADD COLUMN role text NOT NULL DEFAULT 'member' CHECK (role IN ('member', 'viewer'));
```

Check:

```sh
uv run pytest -q              # still green: 58 passed
```

### Step 2: add erin to the matrix

In `db/seed/matrix.sql`: add this line to the header comment table

```sql
--   erin   eng (viewer)  nothing; can read eng documents but cannot write to eng
```

extend the users insert so it ends with:

```sql
  ('dddddddd-dddd-4ddd-8ddd-dddddddddddd', 'dave'),
  ('11111111-1111-4111-8111-111111111111', 'erin');
```

and add this statement just before `INSERT INTO documents`:

```sql
INSERT INTO memberships (user_id, group_id, role) VALUES
  ('11111111-1111-4111-8111-111111111111', 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee', 'viewer');
```

In `apps/api/src/labapi/testing.py`, add to `USERS`:

```python
    "erin": UUID("11111111-1111-4111-8111-111111111111"),
```

Pick the id carefully: my first choice collided with the id `test_api.py` uses for "unknown user", and a test failed for the wrong reason. If a new fixture breaks an unrelated test, look for a collision before looking for a bug.

In `apps/api/tests/test_rls_sql.py`, add to `VISIBLE_TITLES`:

```python
    "erin": {"Eng retro", "Eng roadmap"},
```

### Step 3: red. Viewers must not write

Append to `apps/api/tests/test_rls_sql.py`:

```python
@pytest.mark.usefixtures("seeded")
def test_viewer_cannot_create_in_the_group(app_conninfo: str) -> None:
    with (
        pytest.raises(psycopg.errors.InsufficientPrivilege),
        as_user(app_conninfo, USERS["erin"]) as conn,
    ):
        conn.execute(
            "INSERT INTO documents (owner_id, group_id, title) VALUES (%s, %s, 'sneaky')",
            (USERS["erin"], GROUPS["eng"]),
        )


@pytest.mark.usefixtures("seeded")
def test_viewer_cannot_share_an_existing_document_into_the_group(app_conninfo: str) -> None:
    with as_user(app_conninfo, USERS["erin"]) as conn:
        conn.execute(
            "INSERT INTO documents (id, owner_id, title) VALUES (gen_random_uuid(), %s, 'mine')",
            (USERS["erin"],),
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(
                "UPDATE documents SET group_id = %s WHERE owner_id = %s",
                (GROUPS["eng"], USERS["erin"]),
            )
```

```sh
just py-fix
uv run pytest -q              # expect: exactly 2 failed (the two viewer tests), 59 passed
```

Erin can read the group's documents (the visibility test passes) but the write policies do not know about roles yet.

### Step 4: green. Tighten the write policies

Append to `db/migrations/0002_viewer_role.sql`:

```sql

-- Viewers can read what the group shares (documents_select only asks "are you a member?"),
-- but writing into a group now requires role = 'member'. Policies cannot be edited in place,
-- so each one is dropped and recreated.

DROP POLICY documents_insert ON documents;
CREATE POLICY documents_insert ON documents
  FOR INSERT TO app_user
  WITH CHECK (
    owner_id = (SELECT app_user_id())
    AND (
      group_id IS NULL
      OR EXISTS (
        SELECT 1 FROM memberships m
        WHERE m.group_id = documents.group_id
          AND m.user_id = (SELECT app_user_id())
          AND m.role = 'member'
      )
    )
  );

DROP POLICY documents_update ON documents;
CREATE POLICY documents_update ON documents
  FOR UPDATE TO app_user
  USING (owner_id = (SELECT app_user_id()))
  WITH CHECK (
    owner_id = (SELECT app_user_id())
    AND (
      group_id IS NULL
      OR EXISTS (
        SELECT 1 FROM memberships m
        WHERE m.group_id = documents.group_id
          AND m.user_id = (SELECT app_user_id())
          AND m.role = 'member'
      )
    )
  );
```

Check:

```sh
uv run pytest -q              # expect: 61 passed
```

Now add the same rules at the CLI level: one row to each table in `packages/cli/tests/features/documents.feature`: `| erin  | Eng retro, Eng roadmap |` in the visibility table, and `| erin  | eng   | fails with "HTTP 403"  |` in the create-in-a-group table. (Add them now, not in step 3: a viewer creating in eng succeeds before the policy change, so they would add a third red test and blur the count.)

```sh
just ci                       # expect: 63 passed, ruff and mypy clean
```

### Step 5: upgrade your real database

Your `labdb` already has `0001` applied and data in it. The migration runner applies only what is new, and `seed` clears the tables before loading, so this is safe to repeat:

```sh
just migrate                  # expect: applied: 0002_viewer_role
just seed                     # reloads the matrix, now with erin
export LAB_USER_ID=11111111-1111-4111-8111-111111111111   # erin
uv run lab whoami
uv run lab docs list                                       # Eng retro, Eng roadmap
uv run lab docs create "Nope" --group eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee   # HTTP 403
uv run lab docs create "Fine"                              # private documents still work
```

### Complexity

The membership lookup stays one primary-key probe, O(log M), because the `(user_id, group_id)` key still covers it. The `role` filter is checked on the row that probe finds, so it adds O(1).

### Must versus not necessary

- **Must:** a new migration file, tests for both the `INSERT` and `UPDATE` paths, and a seed that matches the tests.
- **Not necessary:** roles as a separate table. A `CHECK` on a text column is enough for two roles. At five or more roles, or per-role permissions, move to a `roles` table. That is Lab 02, ABAC and RBAC.

### Commit and PR

```sh
git add -A
git commit -m "feat: read-only viewer role for group members"
git push -u origin feat/viewer-role
```

## Report back

For each exercise you did, send: the red count you saw, the green count, anything that differed from this guide, and one thing that surprised you.
