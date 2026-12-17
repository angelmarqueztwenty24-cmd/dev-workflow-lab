# Lab 04: one container engine, a TypeScript toolchain, and a backend for frontend

**Goal.** Three things, in the order that makes each safe:

1. **Stop two Docker engines from silently serving two databases** (the Lab 03 incident). Pin one engine for this repo, and make `just` refuse to start anything when the engine is wrong.
2. **Add a real TypeScript toolchain**: pnpm workspace, Biome (code), Vitest, and a typed client generated from `packages/contracts/openapi.json`.
3. **Build a backend for frontend (BFF)** that signs users in with Keycloak (authorization code + PKCE), keeps the tokens on the server, and gives the browser only an opaque cookie. Lab 05 puts a web UI on top.

```
 browser ──cookie──▶ BFF :47104 (Hono) ──Bearer token──▶ API :47101 ──▶ Postgres :47102
                       │   ▲
        code + PKCE    ▼   │ tokens (never leave the BFF)
                    Keycloak :47103
```

## Before you start

```sh
git checkout main && git pull
git fetch origin feat/lab-04-bff-toolchain
```

Read `docs/adr/0006-colima-as-the-container-engine.md`, `0007-pnpm-workspace-biome-vitest.md` and `0008-the-bff-holds-the-tokens.md`. The branch is red/green pairs; walk them with `git switch --detach <sha>` and return with `git switch feat/lab-04-bff-toolchain`. Python counts below assume Postgres is up (`just db-up && just migrate`); the TypeScript counts need no services.

## Step 0: pin the container engine (do this first, it is on your machine, not in git)

You have Docker Desktop (`desktop-linux`) and Colima (`colima`). Colima makes itself the current `docker` context when it starts, which is how `docker compose` created a second, empty Postgres while the host port was still served by Docker Desktop's old one. We pin **Colima** (ADR 0006: MIT licensed, no licence terms to track, one VM that also runs the kind cluster, and Terraform and Kubernetes work through a daemon address, not a product).

```sh
# stop the old database in Docker Desktop (the data is disposable: seed and migrate rebuild it)
docker --context desktop-linux compose -f infra/docker/compose.yaml down
colima start --cpu 4 --memory 8 --disk 60     # skip if Colima is already running
docker context ls                              # the * should be colima
```

Then, after you have switched to the branch tip (step 2 installs the guard), the normal flow is:

```sh
just db-up && just migrate && just seed && just warehouse-rebuild
```

To use Docker Desktop instead for one command: `LAB_DOCKER_CONTEXT=desktop-linux just db-up`.

## Step 1: the engine guard

```sh
git switch --detach 9b6f1e0 && uv run pytest -q   # RED: 1 error (no module labapi.engine)
git switch --detach af2249f && uv run pytest -q   # GREEN: 193 passed
```

`apps/api/tests/test_engine_guard.py` runs the checks against a `FakeMachine` (a fake `docker`, `lsof` and `psql`), so no Docker is needed to test Docker logic. Two phases:

- **before** (`check_before`): docker is installed; the current context equals the pin; the engine answers `docker info`; if something listens on the Postgres port it must be a container of this engine (`docker ps --filter publish=PORT`), otherwise "probably another engine is serving it".
- **after** (`check_after`): the cluster `system_identifier` read inside the container equals the one read through the host port. Two different numbers mean two different databases. This is a direct test for the exact bug we hit.

Pattern: a function takes a `Runner` (a callable) instead of calling `subprocess` itself, so the test passes a fake. That is dependency injection at its smallest.

## Step 2: wire the guard into `just` and `mise`

```sh
git switch --detach c30f339 && uv run pytest -q   # RED: 7 failed, 193 passed
git switch --detach 1d61dcf && uv run pytest -q   # GREEN: 200 passed
```

The tests read `just --dump --dump-format json` and `mise.toml`, so they check the real recipe graph, not a copy of it. After this step `db-up` and `idp-up` depend on `engine`, `db-up` runs the "after" check, `export DOCKER_CONTEXT` makes every `docker` call in a recipe use the pin, and `just psql` goes through the same engine.

Try it:

```sh
just engine                                   # engine: colima, reachable
LAB_DOCKER_CONTEXT=desktop-linux just engine  # passes only if Docker Desktop is running; the pin is per command
```

## Step 3: pnpm, and the first TypeScript package

```sh
git switch --detach 8920cba && uv run pytest -q   # 200 passed (chore: npm to pnpm)
git switch --detach e171ede
(cd packages/contracts-ts && pnpm install --frozen-lockfile && pnpm test)   # RED: cannot find ../src/index.ts
git switch --detach 73faaa1 && pnpm install --frozen-lockfile
pnpm -r --if-present test                         # GREEN: 6 passed (vitest)
```

Install pnpm through mise: `mise install` (pnpm 12.25.1 is pinned). `pnpm install` must use `--frozen-lockfile` in CI and by habit.

`packages/contracts-ts/src/schema.d.ts` is **generated** from `openapi.json` (`just gen-ts`). A test regenerates it in memory and fails if the committed file differs: that is how the TypeScript types can never drift from the API. `createApiClient({ baseUrl, token?, fetch? })` wraps `openapi-fetch` and adds the `Authorization: Bearer` header; `fetch` is injectable so tests need no network.

Why TypeScript is **5.9.3**, not 7: the generator's peer range is `^5.x` (ADR 0007).

Biome now formats and lints code, Prettier keeps Markdown/YAML/JSON. Try `just fmt-check` and `just ts-check`.

## Step 4: PKCE and the session store (pure logic)

```sh
git switch --detach 71e7ab8 && (cd apps/bff && pnpm test)   # RED: cannot find src/pkce.ts
git switch --detach 4218931 && (cd apps/bff && pnpm test)   # GREEN: 10 passed
```

- **PKCE (RFC 7636):** the client invents a random `verifier`, sends only `challenge = BASE64URL(SHA256(verifier))`, and later proves it holds the verifier. A stolen authorization code is useless without it. The test uses the RFC's own test vector (`dBjftJeZ...` gives `E9Melhoa...`), the best oracle there is.
- **Session store:** a `Map` from a 256-bit random id to the user's tokens, with expiry; plus a second map of pending logins keyed by `state`. `takePending` returns **and deletes**, so a state works once. Expired entries are swept on writes, so the maps cannot grow forever.

## Step 5: login, callback, logout against a fake IdP

```sh
git switch --detach 6cfb739 && (cd apps/bff && pnpm test)   # RED: cannot find src/app.ts
git switch --detach 6955c93 && (cd apps/bff && pnpm test)   # GREEN: 27 passed
```

`test/helpers.ts` is a fake Keycloak: it takes the PKCE challenge from the redirect and **verifies the verifier at the token endpoint**, like the real one. Read `test/auth.test.ts` and notice what is asserted: the redirect contains S256 and a fresh `state` but never the secret or verifier; the cookie is `HttpOnly; SameSite=Lax`; no token appears in any response header or body; an unknown or replayed state is a 400; an ID token for another issuer or audience is a 502; a session id the browser brought along is destroyed (session fixation); `returnTo` must be a relative path (open redirect); logout is POST-only and needs the CSRF header.

## Step 6: the `/api` proxy, refresh and CSRF

```sh
git switch --detach 4f49803 && (cd apps/bff && pnpm test)   # RED: 11 failed, 30 passed
git switch --detach e8a3df1 && (cd apps/bff && pnpm test)   # GREEN: 41 passed
```

Rules the tests pin down: no session is a 401 and never reaches the API; only `documents`, `documents/<id>`, `provenance` and `me` can be reached (ids are `[0-9A-Za-z_-]+`, so `%2f` and `%2e%2e` get a 404); the browser's `cookie` and `authorization` are dropped and replaced by the session's bearer token; the API's `set-cookie` is dropped; writes need `X-Requested-With`; the access token is refreshed 30 seconds before expiry, **once** even with three parallel requests (the refresh call is shared as one promise per session); a failed refresh ends the session.

## Step 7: Keycloak client, port 47104, config, entrypoint

```sh
git switch --detach e3a73b5 && uv run pytest -q   # RED: 7 failed, 198 passed (and 1 TypeScript file fails)
git switch --detach ce77391 && uv run pytest -q   # GREEN: 205 passed
```

Python tests read `infra/keycloak/lab-realm.json` and assert that `lab-bff` is confidential, standard flow only (no password grant, no implicit, no service account), enforces S256 PKCE, has exactly one redirect URI (`http://127.0.0.1:47104/auth/callback`), gets the `lab-api` audience, and that the dev secret in the realm matches the BFF default. `infra/ports.env` gains `LAB_PORT_BFF=47104`.

## Step 8: run it for real (only possible on your machine)

```sh
git switch feat/lab-04-bff-toolchain
just idp-up                     # Keycloak on 47103; re-imports the realm only on a fresh container
```

If Keycloak was already running with the old realm, the new client does not exist yet. Recreate it: `docker compose -f infra/docker/compose.yaml --profile idp down` then `just idp-up` (data is disposable).

```sh
# terminal 1
just api-dev
# terminal 2
just bff-dev                    # bff listening on http://127.0.0.1:47104
```

Then in a browser open `http://127.0.0.1:47104/auth/login` (use `127.0.0.1`, not `localhost`: the registered redirect URI and the cookie both belong to that exact host), sign in as `alice` / `lab-dev`, and you land on `/`. A plain `404 Not Found` there is correct: the UI is Lab 05, which makes `http://127.0.0.1:47105` the door (this URL keeps working because the realm lists both callbacks). Check, in the same tab:

- `http://127.0.0.1:47104/auth/me` shows alice's id and her groups (`eng`, `sales`).
- `http://127.0.0.1:47104/api/documents` shows the four documents alice may see (her draft, and the `eng` and `sales` ones). Other people's private documents are absent: row-level security still applies behind the BFF.
- In dev tools, Application tab, the cookie `lab_session` is `HttpOnly` with `SameSite=Lax`, and `document.cookie` in the Console prints `''`: scripts on the page cannot read it.

Then prove CSRF protection and logout from the Console, as one line. The expected result is `200 403 200 204 401`: signed in, logout refused without the header, still signed in, logout with the header, signed out.

```js
(async () => {
  const s = async (u, o) => (await fetch(u, o)).status;
  console.log(
    await s("/auth/me"),
    await s("/auth/logout", { method: "POST" }),
    await s("/auth/me"),
    await s("/auth/logout", {
      method: "POST",
      headers: { "X-Requested-With": "lab" },
    }),
    await s("/auth/me"),
  );
})();
```

Verified live on 2026-12-15 on a Mac with Colima, Keycloak 26.0, the API and the BFF running together.

### Troubleshooting

- **`docker context is 'colima' but...` / `'desktop-linux'`:** the guard working. Use `docker context use colima` or set `LAB_DOCKER_CONTEXT`.
- **`just engine` says the engine is not answering:** `colima start`.
- **Port 47102 answered by another engine:** `docker --context desktop-linux compose -f infra/docker/compose.yaml down`, then `just db-up`.
- **`ERR_PNPM_IGNORED_BUILDS`:** a new dependency wants an install script. Decide on purpose, then set it in `allowBuilds` in `pnpm-workspace.yaml`.
- **Login loops or "Invalid redirect_uri":** Keycloak still has the old realm; recreate the container (step 8).
- **`/auth/me` is `401` after the page sat idle for a long time:** Keycloak's SSO session idles out after about 30 minutes by default, so the BFF's refresh is refused, the BFF ends the session (as its tests require) and you sign in again. Not a bug.
- **`Unknown or expired login attempt` (400):** the BFF restarted between login and callback (state is in memory), or you reused the callback URL.

## Mutation checks (all were run; each was caught)

For `apps/bff/src`, edit, run `(cd apps/bff && pnpm test)`, then `git checkout -- apps/bff/src`. At the branch tip the BFF has 45 tests, so a single caught mutation reads `1 failed | 44 passed (45)`; the `failed` number is the one to compare.

| #   | File and edit                                                                 | Expected |
| --- | ----------------------------------------------------------------------------- | -------- |
| 4.1 | `pkce.ts`: `digest("base64url")` becomes `digest("hex")`                      | 2 failed |
| 4.2 | `session.ts`: delete `this.pending.delete(state);` in `takePending`           | 2 failed |
| 5.1 | `app.ts`: delete `if (previous) store.destroy(previous);`                     | 1 failed |
| 5.2 | `app.ts`: delete the CSRF `if` line in `/auth/logout`                         | 1 failed |
| 5.3 | `app.ts`: `httpOnly: true` becomes `false`                                    | 1 failed |
| 5.4 | `app.ts`: delete `claims.iss !== config.issuer                                |          | `   | 1 failed |
| 5.5 | `app.ts`: `!audienceMatches(claims.aud, config.clientId)` becomes `false`     | 1 failed |
| 5.6 | `app.ts`: delete ` && !value.startsWith("//")` in `safeReturnTo`              | 1 failed |
| 5.7 | `app.ts`: `code_challenge_method: "S256"` becomes `"plain"`                   | 1 failed |
| 6.1 | `app.ts`: add `"cookie",` and `"authorization",` to `FORWARD_REQUEST_HEADERS` | 1 failed |
| 6.2 | `app.ts`: delete the `"set-cookie",` line in `DROP_RESPONSE_HEADERS`          | 1 failed |
| 6.3 | `app.ts`: `[0-9A-Za-z_-]+` becomes `[0-9A-Za-z_%.-]+`                         | 1 failed |
| 6.4 | `app.ts`: add `"POST"` to `SAFE_METHODS`                                      | 1 failed |
| 6.5 | `app.ts`: `if (!inflight) {` becomes `if (true) {`                            | 1 failed |
| 6.6 | `app.ts`: `REFRESH_SKEW_MS = 30_000` becomes `0`                              | 3 failed |

For the engine guard, run `uv run pytest -q apps/api/tests/test_engine_guard.py` after changing `engine.py` (`if current != pinned:`, `if outside != inside:` or `if code != 127 and listener:` each to `if False:`): 1 failed each. For the wiring, run `test_engine_wiring.py` after `db-up: engine` becomes `db-up:`, after the default `"colima"` in the justfile becomes `"default"`, or after `DOCKER_CONTEXT` in `mise.toml` changes: 1 failed each. For the contracts, change `Bearer ${` to `Token ${` in `packages/contracts-ts/src/index.ts`, or `"/health"` to `"/healthz"` in `packages/contracts/openapi.json`, then `(cd packages/contracts-ts && pnpm test)`: 1 failed each.

## Complexity

- **Session lookup:** O(1) average (hash map). Space O(S) for S live sessions plus P pending logins. The sweep on every create is O(S + P); fine at lab scale, and a TTL-capable store (Redis) removes it.
- **Proxy:** O(1) work per request plus streaming the body; the allowlist is one regular expression over a short path. Body of a write is read fully into memory: O(B).
- **Refresh:** one token call per session per expiry window, not per request: with R parallel requests, O(1) calls instead of O(R).
- **PKCE:** one SHA-256 over 43 bytes, O(1).
- **Contract drift test:** O(size of openapi.json) per run.
- **Engine guard:** a handful of subprocess calls, each O(1); it runs once per `db-up`.

## Data structures, algorithms and patterns used

- **Data structures:** hash maps with expiry timestamps, a map of in-flight promises (single flight), a regular-expression allowlist, a `Set` of safe methods.
- **Algorithms:** S256 PKCE (SHA-256 plus base64url), single-flight request coalescing, lazy expiry plus periodic sweep.
- **Patterns:** backend for frontend, confidential OIDC client, server-side session, double-submit-free CSRF by custom header, allowlist reverse proxy, dependency injection of `fetch`, `now` and a command runner, fake server in a test (fake IdP, fake API), contract-first with generated types and a drift test, guard-before-and-after around a side effect.

## Must, and not necessary

**Must:**

- Never give tokens to the browser; give it a random opaque session id in an `HttpOnly` cookie.
- Use PKCE and a one-time `state`; check issuer and audience of what the IdP returns.
- Create a new session at login (fixation) and allow only same-site relative `returnTo` (open redirect).
- Protect every state-changing route against CSRF; GET must not change state.
- Allowlist what the proxy can reach, and strip credentials in both directions.
- Know which container engine you are talking to, and check it in the tool that starts things.
- Keep generated types generated, with a test that notices drift.

**Not necessary yet:**

- Turborepo (two TypeScript packages), Redis sessions (one process), GraphQL (one client), shadcn and Tailwind (no UI yet), Playwright (no UI), RP-initiated logout at Keycloak, token revocation on logout, and a cookie `Secure` flag on plain-http localhost.

**Better or existing solutions to know about:**

- **oauth2-proxy** or your gateway's OIDC support when you only need "must be signed in" and not custom API rules.
- **openid-client** (the `panva` library) when you want certified OIDC behaviour (discovery, JWKS, nonce, DPoP) instead of the small hand-written flow here. Our flow is deliberately small so you can read all of it; for production, prefer a maintained library and keep these tests.
- **`jose`** to verify ID token signatures when the token does not arrive straight from the token endpoint over TLS.
- **Hono's own `hono/csrf` middleware** is origin-based and could replace the custom header check; we used the header because it is the simplest thing that is easy to test and explain.
- **Podman or Rancher Desktop** remain valid engines; the guard only needs a context name.
- **mise tasks** could replace `just` later; not worth it while `just` is the one entry point.

## Optional stretch exercises

1. **RP-initiated logout.** On logout redirect to Keycloak's end-session endpoint with `id_token_hint` and `post_logout_redirect_uri` (the realm already lists the post-logout URI), and prove it with the fake IdP.
2. **Shared session store.** Define a `SessionStore` interface and a second implementation backed by a Map you serialise to disk; run the whole test suite against both.
3. **A CSRF token alternative.** Replace the header with a double-submit cookie and compare the tests you must change.
4. **Rate-limit `/auth/login`.** Add a token bucket per IP and test it with an injected clock.
5. **Nonce.** Add an OIDC `nonce` to the login redirect and check it in the ID token.

## Report back

Paste: the red and green counts for each step (steps 1 to 7, and 205 plus 45 at the tip), the output of `just engine` and of `just db-up`, the result of the console line in step 8, whether the browser login worked, and any mutation result that differs from the tables.
