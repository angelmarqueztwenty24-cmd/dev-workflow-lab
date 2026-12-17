# Lab 05: a web console on top of the BFF

**Goal.** Build a clean dashboard (shadcn/ui) with real flows, without ever giving the browser a token:

1. **Make the web app the browser's one door** (port 47105) and let Vite forward `/auth` and `/api` to the BFF.
2. **Build a safe data layer**: a typed API client that adds the CSRF header to writes, turns failures into readable messages, and treats 401 as "signed out".
3. **Build the screens**: sign in, Overview, Documents (search, paging, create, edit, delete) and Activity (a provenance timeline), with loading, empty and error states, dark mode and a phone layout.
4. **Test at two levels**: components with msw, and a real browser with Playwright.

**The metaphor for this lab: a coat check.** You hand over your coat (your login) and get a numbered ticket (the `lab_session` cookie). The counter (the BFF) keeps the coat (the tokens). The ticket is useless to anyone who does not stand at that counter, and the counter never hands the coat back. This lab builds the lobby around the counter: the doors, the signs, the queue.

```
 browser ──▶ web :47105 (Vite) ──/auth, /api──▶ BFF :47104 ──Bearer──▶ API :47101 ──▶ Postgres :47102
   only talks to one origin                      keeps the coat            Keycloak :47103
```

Short answers to remember: _one origin_ (no CORS, first-party cookie), _401 is an answer_, _the server decides, the UI only hides_, _remove first, put back if refused_.

## Before you start

```sh
git fetch origin
git switch feat/lab-05-web-ui
pnpm install --frozen-lockfile
```

Read `docs/adr/0009-vite-react-shadcn-web-app.md`. The branch is red/green pairs; walk them with `git switch --detach <sha>` and return with `git switch feat/lab-05-web-ui`. The Python counts assume Postgres is up (`just db-up && just migrate`); the web counts need no services.

At the branch tip: **207 Python, 46 BFF, 6 contract, 53 web tests, and 2 browser tests.**

## Step 1: the web origin (port 47105, two exact redirect URIs)

Red `577087e`, green `160aa60`. The port registry gains `LAB_PORT_WEB=47105`; the BFF's default public URL becomes `http://127.0.0.1:47105`; the Keycloak client `lab-bff` lists exactly two redirect URIs (47105 and 47104 callbacks, no wildcard).

|       | Python               | BFF                 |
| ----- | -------------------- | ------------------- |
| red   | 2 failed, 203 passed | 1 failed, 45 passed |
| green | 205 passed           | 46 passed           |

**Why two URIs and no wildcard:** a redirect URI is where Keycloak sends the login code. A wildcard lets an attacker register a look-alike address and receive it.

## Step 2: scaffold `apps/web`

Red `2eb949b` (the dev server contract: host `127.0.0.1`, port 47105, proxy for `/auth` and `/api`: 2 Python tests fail), green `7805bc5` (206 Python, 1 web test, build works).

Look at: `vite.config.ts` (proxy and test config), `components.json`, `src/index.css` (the colour tokens, light and dark), `src/components/ui/*` (the shadcn components), `src/test/setup.ts` (msw lifecycle, with unmatched requests failing the test).

```sh
just ui-build        # tsc --noEmit && vite build
```

**Note on shadcn.** The shadcn registry could not be reached while this lab was built, so the sixteen components were written by hand in the same shape the CLI produces. On your machine `pnpm dlx shadcn@latest add <name>` works (from `apps/web`). Review its diff before keeping it.

## Step 3: the API client, query policy and session hooks

Red `d60564d` (test files cannot import what does not exist yet: 3 files fail), green `44a27f8` (20 web tests).

- `src/lib/api.ts`: `createWebApi()` wraps the generated client. A middleware adds `X-Requested-With` to every non-GET; failures become `ApiError` (with the server's own words when safe), `UnauthorizedError` (401), or "Cannot reach the server".
- `src/lib/query-client.ts`: never retry a 4xx, retry other failures twice, no refetch on focus, 30 s fresh.
- `src/lib/session.ts`: `useSession()` (401 becomes "signed out"), `useLogout()` (clears every cached non-session query so the next person on this browser sees nothing of yours), `loginUrl(returnTo)` (same-site paths only: `//` and `/\` are rejected).

Two bugs worth remembering. (1) openapi-fetch captures `globalThis.fetch` when the client is created, which is before msw patches it, so every test went to the real network. Fix: pass `fetch: (request) => globalThis.fetch(request)`. (2) The generated types say `body` is required on create and the provenance `kind` is an enum; the tests were fixed to match (type-only edits, in the green commit).

## Step 4: Documents

Commit `9c8dca5` (tests and page together), with `03e6fd6` fixing one test.

**Honest note:** `9c8dca5` has one failing test (36 passed, 1 failed). The test that checks the delete rollback was wrong, not the code; `03e6fd6` fixes it (37 passed). I did not rewrite history to hide that.

What the page does: debounced server-side search (`q`), "Load more" with the API's cursor (`after`), a create dialog (title, body, group picker listing only _your_ groups), an edit dialog (title and body; the group cannot change), edit and delete **only on your own documents**, a confirm before delete, the row disappears at once and returns if the server refuses, and toasts for success.

Files: `src/lib/documents.ts` (hooks), `src/features/documents/*`, `src/test/backend.ts` (an in-memory API for tests: cursor paging, search, 403, 422).

**Mutation checks I ran** (edit, run `(cd apps/web && pnpm test)`, then `git checkout -- apps/web/src`): 11 of 11 now caught.

| #   | File and edit                                                                          | Expected |
| --- | -------------------------------------------------------------------------------------- | -------- |
| 4.1 | `documents-page.tsx`: `const mine = d.owner_id === me?.user_id;` becomes `true`        | 2 failed |
| 4.2 | `documents-page.tsx`: `useDebounced(search.trim(), 300)` becomes `search.trim()`       | 1 failed |
| 4.3 | `documents.ts`: delete `...(pageParam ? { after: pageParam } : {})`                    | 1 failed |
| 4.4 | `documents.ts`: delete the `for (const [key, data] of context?.snapshot ...)` rollback | 1 failed |
| 4.5 | `documents.ts`: make the optimistic `pages.map(...)` return `data.pages`               | 2 failed |
| 4.6 | `document-dialog.tsx`: `{!editing && (` becomes `{true && (`                           | 1 failed |
| 4.7 | `document-dialog.tsx`: `if (!title.trim()) {` becomes `if (false) {`                   | 1 failed |
| 4.8 | `document-dialog.tsx`: stop sending `group_id`                                         | 2 failed |
| 4.9 | `documents.ts`: `getNextPageParam` returns `undefined`                                 | 1 failed |

4.4 and 4.5 **survived** the first version of the tests. Why: after any delete the code refetches, so the screen ends up correct even with no rollback. Only a test that makes the refetch hang (`src/lib/documents.test.tsx`) can tell "rolled back" from "re-fetched". That is the lesson: a test that cannot distinguish two causes proves neither.

## Step 5: the shell, sign-in gate, Overview and Activity

Red `2c22490` (the test file imports `app-routes.tsx`, which does not exist: 1 file fails, 36 pass), green `0f794b2` (53 passed).

- `src/app/app-routes.tsx`: loading screen, error card with Try again, sign-in page when signed out, otherwise the shell with four routes and a "Page not found".
- `src/app/shell.tsx`: sidebar on wide screens, the same navigation in a drawer on small ones, an account menu (your groups, Sign out), a theme toggle.
- `src/lib/theme.ts`: dark mode is the class `dark` on `<html>`; the choice is kept in `localStorage` inside try/catch (storage can be blocked) and falls back to the system setting.
- Overview: counts and recent documents (at most five); the count reads `50+` when more pages exist.
- Activity: you type a trace id, it is checked against the API's own pattern before any request, the id lives in the address (`/activity?trace=trc_demo_one`) so a lookup can be shared, and events are shown oldest first.

Mutation checks (11 run, 9 caught at once, 1 caught after I added a test, 2 are explained below):

| #    | File and edit                                                                      | Expected                         |
| ---- | ---------------------------------------------------------------------------------- | -------------------------------- |
| 5.1  | `app-routes.tsx`: let a signed-out visitor into the shell                          | 2 failed                         |
| 5.2  | `app-routes.tsx`: the `*` route renders Overview instead of "Page not found"       | 1 failed                         |
| 5.3  | `shell.tsx`: the drawer's `onNavigate` does nothing                                | 1 failed                         |
| 5.4  | `theme.ts`: delete `localStorage.setItem(KEY, next);`                              | 1 failed                         |
| 5.5  | `theme.ts`: delete the `classList.toggle("dark", ...)`                             | 2 failed                         |
| 5.6  | `activity-page.tsx`: `if (value === trace) void query.refetch();` becomes `return` | 1 failed                         |
| 5.7  | `activity-page.tsx`: reverse the events                                            | 1 failed                         |
| 5.8  | `overview-page.tsx`: drop the `+` for more pages                                   | 1 failed                         |
| 5.9  | `overview-page.tsx`: `docs.slice(0, 5)` becomes `docs`                             | 2 failed (after adding the test) |
| 5.10 | `sign-in.tsx`: `loginUrl(pathname + search)` becomes `loginUrl("/")`               | 1 failed                         |

Two mutants did not fail, and that is fine: `end: true` becomes `end: false` on the Overview link is **equivalent** (react-router never treats `/` as a prefix of `/documents`), and removing the client-side trace-id check changes nothing a user can see, because the data hook refuses to run for a malformed id anyway (defense in depth).

## Step 6: the demo trace

Red `b1ca59a` (1 Python test fails), green `d2ec58e` (207 Python).

The Activity page needs events to be worth looking at. `db/seed/demo-trace.sql` adds one trace, `trc_demo_one`, of six events (run started to deployed) recorded by alice and bob. `just seed-demo` loads the users matrix and then the trace. The test loads it **twice** and checks you still get exactly six events, oldest first (the file deletes its own old rows first; removing that line makes the test fail).

## Step 7: the browser tests

Commit `6be1961`. `apps/web/e2e/fake-bff.ts` is a small Hono server that behaves like the BFF's two dialects (`/auth/*` and `/api/*`) and is typed with the generated contract. `playwright.config.ts` starts it on 47196 and Vite on 47195 (inside the repo's port block; deliberately not in the registry, because they exist only while the tests run).

```sh
pnpm --filter @lab/web exec playwright install chromium    # once, downloads a browser
just ui-e2e
```

Expected: `2 passed`. One test walks the whole journey (sign in, create, search, edit, delete, activity, dark mode surviving a reload, sign out and a reload to prove the session is gone); the other checks the phone layout. Screenshots land in `apps/web/test-results/` (git-ignored). Open them: they are how I checked the layout, and they found four things worth fixing (a drawer captured mid-animation, a bright toast in dark mode, extra space above the table header, rows of uneven height).

## Step 8: run it for real (only possible on your machine)

```sh
just idp-up        # if you pulled the new realm file: just idp-down first, then just idp-up
just seed-demo     # users, documents and the demo trace (resets data)
```

Then one command per terminal tab:

```sh
just api-dev
just bff-dev
just ui-dev
```

Open `http://127.0.0.1:47105` (use `127.0.0.1`, not `localhost`), click Sign in, and log in as `alice` / `lab-dev`. Walk it:

1. Overview shows 4 documents, groups `eng` and `sales`.
2. Documents: create "Launch plan" in `eng`, search `launch`, edit it, delete it. "Eng retro" belongs to bob, so it has no `⋯` menu.
3. Activity: enter `trc_demo_one` and see six events. Enter `hello` and see the red hint. Enter `trc_unknown_x` and see "No events".
4. Moon icon: dark mode, and it survives a refresh. Account menu, Sign out.
5. Narrow the window: the sidebar becomes a menu button.

### Troubleshooting

- **"Invalid parameter: redirect_uri":** Keycloak imports the realm only when its container is created. Run `just idp-down` and `just idp-up`, then check `docker exec dev-workflow-lab-idp-1 grep -c 47105 /opt/keycloak/data/import/lab-realm.json` prints 2.
- **"Could not check your session (502)":** the web server cannot reach the BFF. Is `just bff-dev` running? `curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:47104/auth/me` should print 401.
- **You still see "Lab console / Hello":** your checkout is behind. `git pull`.
- **`just ui-e2e` says "Found another Vite dev process for this project":** Vite 8 allows one dev server per project, even on another port, and `just ui-dev` is running. The test config now starts its own with `--bypass-lock`, so pull the latest. (Stopping `ui-dev` first also works.)
- **Several `just` commands in one terminal:** `api-dev`, `bff-dev` and `ui-dev` never return; each needs its own tab. `Address already in use` means that one is already running.
- **Idle for about 30 minutes, then 401:** Keycloak's SSO session expired, the BFF could not refresh, and ended your session. That is by design: sign in again.

## Complexity

- **Search:** one request per finished word, not per keystroke (debounce 300 ms): O(1) requests per pause. Server side it is one indexed query.
- **Paging:** each "Load more" fetches 50 rows with a cursor, O(page) per click; the list in memory is O(N) for N loaded rows. A table of thousands of rows would need virtualisation, which is not needed here.
- **Optimistic delete:** O(N) to filter the cached pages once; the snapshot is O(N) space. Rollback restores it.
- **Cache keys:** the search text is part of the key, so each search is cached separately: O(Q) entries for Q distinct searches.
- **Trace timeline:** O(E) to render E events; the API returns them already ordered.

## Data structures, algorithms and patterns used

- **Data structures:** the query cache (a map from key to data), pages with cursors, a set of safe HTTP methods, a record from event kind to label.
- **Algorithms:** debounce (a timer reset on each change), cursor pagination, optimistic update with snapshot and rollback, retry with exponential backoff and "never retry a 4xx".
- **Patterns:** one origin and a reverse proxy (backend for frontend), server state versus UI state, error as a value (`unwrap`), fake at the network edge (msw), page-object-free end-to-end tests with role-based locators, typed fakes from the generated contract, controlled forms, URL as state (`?trace=`).

## Must, and not necessary

**Must:**

- The browser talks to one origin; tokens never reach it.
- Every write sends the CSRF header; every 401 is handled as "signed out".
- Clear cached data on sign-out.
- Only same-site `returnTo`.
- Keep the UI honest about permissions, but let the server decide: hiding a button is not a rule.
- Loading, empty and error states for every list.
- Accessible names on buttons and fields (the tests find things the way a screen reader does).

**Not necessary yet:**

- Server rendering, a global client store, a component library as a dependency, Storybook, i18n, virtual lists, a design-token pipeline, visual-regression screenshots in CI.

**Better or existing solutions to know about:**

- **shadcn CLI** for adding components (the registry was blocked here), **TanStack Table** when the table needs column sorting and resizing, **React Hook Form + Zod** when forms grow beyond two fields (these forms are small enough that plain state is clearer), **TanStack Router** if you want type-safe routes, **Lighthouse CI** and **axe** (`@axe-core/playwright`) for accessibility checks, **Chromatic/Playwright snapshots** for visual regressions.

## Optional stretch exercises

1. **Accessibility test.** Add `@axe-core/playwright` and assert no violations on each page.
2. **Edit conflict.** Two tabs edit the same document; show a message when the second save would overwrite (use `updated_at`).
3. **Group filter.** Add a group dropdown to Documents and put it in the URL like `?trace=`.
4. **Keyboard shortcut.** `/` focuses the search box; test it.
5. **A real-stack e2e.** A second Playwright project that runs against the live stack (Keycloak, BFF, API) behind an environment variable, skipped by default.

## Report back

Paste: the red and green counts for steps 1 to 7 (or just the tip: 207 Python, 46 BFF, 53 web), the result of `just ui-e2e`, whether the walk in step 8 worked, and anything that looked wrong, ideally with a screenshot.
