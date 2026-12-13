# Lab 02: access with a real identity provider

**Goal.** Replace the forgeable `X-User-Id` header with a signed token from an open-source identity provider (IdP), and keep every Lab 01 guarantee intact. The API now answers "who are you?" by verifying a token, and Postgres still answers "what may you see?" with row-level security.

**What changes, in one picture.**

```
lab CLI ── Authorization: Bearer <JWT> ──▶ API ── verify signature, issuer, audience, expiry
   ▲                                        │            (public keys fetched once from the IdP)
   │ token                                  ▼
 Keycloak (realm "lab")               sub = users.id ──▶ set_config('app.user_id') ──▶ RLS
```

## Before you start

```sh
git checkout main && git pull
just db-up && just migrate && just test           # 94 passed
git fetch origin feat/lab-02-access
```

The branch has a decision record, five **red** (tests only) and **green** (smallest change) pairs, a small logging fix, a test-isolation fix, then the ports pair (red `c752a9a`, green `59d69c7`). Walk them with `git switch --detach <sha>`; `git switch main` returns you. Steps 1 to 5 need only Postgres. Keycloak is needed only in step 6.

## Concepts

- **Authentication vs authorization.** Authentication is proving who you are. Authorization is deciding what you may do. The IdP does the first. Postgres RLS does the second. The API reads exactly one claim, `sub`, and nothing else from the token. This is the main design decision (ADR 0004): groups and roles stay in the database, so the matrix lives in one place.
- **JWT (JSON Web Token).** Three base64 parts: header, claims, signature. The signature proves the IdP issued it and nobody changed it. It does not hide the contents: anyone can read a JWT, so never put secrets in one.
- **JWKS (JSON Web Key Set).** The IdP publishes its _public_ keys at a URL. The API downloads them once, caches them, and verifies signatures locally. There is no call to the IdP per request, and no shared secret to leak.
- **The four checks.** Signature (who made it), `iss` (which IdP), `aud` (which API it was meant for) and `exp` (it has not expired). Skipping `aud` is a classic bug: a token issued for another API would be accepted here.
- **Algorithm allow-list.** The API accepts only `RS256` and never believes the token's own header about which algorithm to use. That closes the old "alg: none" and "sign with the public key as an HMAC secret" attacks.
- **`sub` is the user id.** The lab realm gives each user the same UUID as `db/seed/matrix.sql`, so `sub` equals `users.id` and no mapping table is needed yet.

## Design

| Piece              | Where                                            | Decision                                                                        |
| ------------------ | ------------------------------------------------ | ------------------------------------------------------------------------------- |
| IdP choice         | `docs/adr/0004-keycloak-as-identity-provider.md` | Keycloak 26.x; Zitadel compared and kept as the lighter swap                    |
| Token verification | `apps/api/src/labapi/oidc.py`                    | pure function, key supplied by a resolver, so it is testable without an IdP     |
| Key fetching       | `jwks_key_resolver` in the same file             | PyJWT's `PyJWKClient`: cached, refetches once on an unknown key id              |
| Wiring             | `apps/api/src/labapi/auth.py`                    | one `Authenticator` built at startup; `oidc` is the default mode                |
| Dev backdoor       | `auth_mode = "dev-header"`                       | opt-in only, not in the contract, warns on startup                              |
| Contract           | `packages/contracts/openapi.json`                | security scheme becomes `OidcBearer` (HTTP bearer)                              |
| CLI                | `packages/cli/src/labcli/main.py`                | `--token` / `LAB_TOKEN`; `--user` kept for dev-header APIs                      |
| Keycloak           | `infra/docker/compose.yaml` profile `idp`        | opt-in (`just idp-up`), localhost only, realm imported from JSON                |
| Realm as code      | `infra/keycloak/lab-realm.json`                  | five users with the seed UUIDs, one public client `lab-cli`, audience `lab-api` |
| Sign-in helper     | `scripts/get-token.sh`, `just token <user>`      | password grant, for throwaway lab users only                                    |
| 403 message        | `_cannot_write_to_group` in `main.py`            | a viewer is told "read-only", a non-member "not a member"                       |

## Step 1: verify a token (pure logic)

```sh
git switch --detach 79a26cb
uv run pytest -q          # RED: 1 error (collection stops: labapi.oidc does not exist)
git switch --detach bce3db8
uv run pytest -q          # GREEN: 105 passed
```

Read `apps/api/tests/test_oidc.py` first. Eleven tests, each one a way a token can be wrong: expired, wrong issuer, wrong audience, signed by another key, unsigned, wrong algorithm, no expiry, no subject, subject not a UUID, garbage. The tests mint their own tokens with a throwaway RSA key (`mint_token` in `labapi/testing.py`), so no IdP is involved.

**Mutation checks.** Edit `apps/api/src/labapi/oidc.py`, run `uv run pytest apps/api/tests/test_oidc.py -q`, then `git checkout -- apps/api/src/labapi/oidc.py`:

| Mutation                                               | Expected                                                |
| ------------------------------------------------------ | ------------------------------------------------------- |
| add `"verify_aud": False,` to the `options` dict       | 1 failed (`test_the_wrong_audience_is_rejected`)        |
| add `"verify_iss": False,` to the `options` dict       | 1 failed (`test_the_wrong_issuer_is_rejected`)          |
| remove `"exp",` from the `require` list                | 1 failed (`test_a_token_without_an_expiry_is_rejected`) |
| add `"verify_signature": False,` to the `options` dict | 6 failed                                                |
| change `ALLOWED_ALGORITHMS` to `["RS256", "HS256"]`    | **0 failed** (see below)                                |

The last row is an honest survivor. PyJWT independently refuses to use an RSA key as an HMAC secret, so the allow-list cannot be made exploitable here. We keep the allow-list anyway: it is the correct rule, it costs nothing, and the library's own guard is a second layer, not a reason to remove ours. A mutation that survives is information, not always a missing test.

## Step 2: authenticate API requests

```sh
git switch --detach b806cc4
uv run pytest -q          # RED: 1 failed, 105 passed, 7 errors
git switch --detach 33fea7d
uv run pytest -q          # GREEN: 113 passed
```

Notice three things in this commit:

1. **The safe mode is the default.** `Settings().auth_mode` is `"oidc"`. One test pins this, because an unsafe default is the kind of regression nobody notices.
2. **An existing test had to change.** `test_pooled_connection_never_leaks_identity` builds an app with default settings, which is now real authentication. It now passes `auth_mode="dev-header"` explicitly. Flipping a default breaks callers that relied on it; that is the point.
3. **The old header is ignored in `oidc` mode.** `test_the_old_identity_header_is_ignored` sends a perfectly valid `X-User-Id` and expects 401.

The contract changed (`securitySchemes` is now `OidcBearer`), so `just contract` ran, and the drift test would have failed without it. The generated client did not change.

**Mutation checks** (edit `apps/api/src/labapi/auth.py` or `config.py`, run `uv run pytest apps/api/tests/test_auth_api.py -q`, then `git checkout --` the file):

| Mutation                                                                                                 | Expected                                                  |
| -------------------------------------------------------------------------------------------------------- | --------------------------------------------------------- |
| in `build_authenticator`, replace the `if settings.auth_mode == "dev-header":` condition with `if True:` | 4 failed                                                  |
| in `oidc_authenticator`, make the message `f"Invalid: {exc}"`                                            | 1 failed (reason leaked)                                  |
| in `config.py`, default `auth_mode` to `"dev-header"`                                                    | 1 failed (`test_the_safe_default_is_real_authentication`) |
| in `_unauthorized`, change `headers={"WWW-Authenticate": "Bearer"}` to `headers=None`                    | 1 failed                                                  |

## Step 3: the CLI signs in with a token

```sh
git switch --detach f4a8c35
uv run pytest -q          # RED: 5 failed, 113 passed
git switch --detach 2486885
uv run pytest -q          # GREEN: 118 passed
```

**Test isolation (found by running this lab on a real machine).** The first version of these tests read the shell they ran in. With `LAB_USER_ID` exported (from Lab 01.5) and an old API still answering on port 8000, mutation M1 below failed 2 tests instead of 3: `test_a_rejected_token_is_a_readable_error` passed by accident, because the CLI fell back to the old identity and the live API returned the 401 the test was looking for. Unsetting `LAB_USER_ID` gave the expected 3 failed, 2 passed. `packages/cli/tests/conftest.py` now clears the `LAB_*` variables for every CLI test, so this no longer depends on your shell. If your M1 count at commit `2486885` is 2, check `env | grep LAB_` first; the fix is at the tip of the branch.

`lab --token <jwt>` (or `LAB_TOKEN`) sends `Authorization: Bearer <jwt>`. `--user` still works against an API running in `dev-header` mode. Mutations in `packages/cli/src/labcli/main.py`: replace `if state.token:` with `if False:` (3 failed), or add `prefix=""` to `build_bearer_client` (1 failed: the `Bearer ` prefix disappears).

## Step 4: a 403 that tells the truth

```sh
git switch --detach 9905226
uv run pytest -q          # RED: 1 failed, 120 passed
git switch --detach 66234e4
uv run pytest -q          # GREEN: 121 passed
```

Since Lab 01, a read-only viewer who tried to create a document in their group was told "You are not a member of that group", which is false and sends them looking in the wrong place. The fix runs one extra query, only on the error path: it asks `memberships` for the caller's own row (RLS filters it to the caller, so nobody else's role is visible).

Second honest survivor: changing `row["role"] == "viewer"` to `row is not None` fails nothing. On this error path a caller who has a membership row can only be a viewer, because members succeed. The explicit check is there for the day a third role exists. Say so in the code review rather than pretend a test covers it.

## Step 5: the identity provider as code

```sh
git switch --detach d3f4c4d
uv run pytest -q          # RED: 5 failed, 121 passed, 4 errors
git switch --detach 5ee1d21
uv run pytest -q          # GREEN: 130 passed
```

Keycloak is not started by the tests. They guard the quiet failures: realm users that drifted from the seed, an issuer or port that disagrees between the API settings and Compose, a missing audience mapper, a secret or private key committed, the IdP published on every network interface instead of localhost, and `scripts/get-token.sh` (tested against a fake token endpoint).

In the red commit, one test originally passed for the wrong reason: "the provider refuses mallory" is trivially true when the script does not exist. It now also asserts the script actually ran. Same lesson as exercise 3 in Lab 01: a test that passes while the thing is broken proves nothing.

Mutations: change the first `aaaaaaaa-...` id in `infra/keycloak/lab-realm.json` (1 failed), rename `oidc-audience-mapper` (1 failed), delete the `127.0.0.1:` prefix from the idp port mapping in `compose.yaml` (2 failed). Removing `-f` from `curl` in `get-token.sh` fails nothing: a 401 then yields an empty body and the next pipeline step fails anyway. `-f` just makes the error clearer.

One more commit, `9c54542`, makes rejected tokens log at WARNING (INFO is hidden by default, and that line is the only place the rejection reason appears). Two more commits follow: `fdd8a55` isolates the CLI tests from your shell (see the note under step 3) and the ports commits described below. `uv run pytest -q` at the tip of the branch: **138 passed**.

## Ports: move this repo into its own block (between steps 5 and 6)

Your machine runs other labs. This repo now owns one block of host ports, `47100-47199`, all on `127.0.0.1`, and nothing outside it. The block is below the operating system's ephemeral range (49152 and up), so an outgoing connection can never take one of our ports, and it is clear of the usual development ports your other projects use.

| Service  | Before | Now   | Registry                            |
| -------- | ------ | ----- | ----------------------------------- |
| API      | 8000   | 47101 | `LAB_PORT_API` in `infra/ports.env` |
| Postgres | 55432  | 47102 | `LAB_PORT_PG`                       |
| Keycloak | 8180   | 47103 | `LAB_PORT_IDP`                      |

`infra/ports.env` is the registry. `apps/api/tests/test_ports.py` fails if any default in the repo (compose, settings, CLI, scripts, justfile) disagrees with it or strays outside the block. `just ports` prints the registry and shows what is listening in the block. CI keeps the stock 5432 on purpose: a GitHub runner is a fresh machine with nothing else on it.

```sh
git switch --detach c752a9a
uv run pytest -q          # RED: 2 failed, 130 passed, 6 errors
git switch feat/lab-02-access
uv run pytest -q          # GREEN: 138 passed (tests need Postgres on the NEW port, see below)
```

**Do steps 4 and 5 first.** Those commits still default to port 55432, and the tests need Postgres there. Move only after step 5, then restart things in this order:

```sh
unset LAB_DATABASE_URL LAB_DATABASE_ADMIN_URL LAB_PG_PORT LAB_API_URL LAB_USER_ID LAB_TRACE_ID LAB_TOKEN
git switch feat/lab-02-access
just db-down            # stops dev-workflow-lab-postgres-1; the data volume is kept
just db-up              # recreated, now published on 127.0.0.1:47102
just migrate && just seed
just ports              # shows the Postgres container on 47102
uv run pytest -q        # 138 passed
```

What needs a restart, and what does not:

- **Postgres container:** yes, the steps above. Its data survives, only the published port changes. Port 55432 is free again afterwards, so `projectflow-postgres` can start without a clash.
- **A running API:** yes. Stop it (Ctrl-C in its terminal, or `lsof -nP -iTCP:8000 -sTCP:LISTEN` and `kill <PID>`) and start `just api-dev`. It now listens on 47101.
- **Stale exports:** yes, the `unset` line above. An old `LAB_DATABASE_URL` or `LAB_API_URL` pointing at a previous port silently wins over the new defaults (this caused the 55440 confusion in Lab 01).
- **Keycloak:** nothing to restart; step 6 starts it for the first time, on 47103.
- **The CLI:** no restart. Its default URL is now `http://127.0.0.1:47101`, so you no longer need `LAB_API_URL`.

**Not necessary:** a Compose network or per-lab Docker network. Names are already isolated by the Compose project name (`dev-workflow-lab`), so containers and volumes cannot clash with your other labs. Only host ports can.

## Step 6: run it for real (this is the first live run)

> **Verified on a real machine.** Run on a Mac with Docker: the image tag `quay.io/keycloak/keycloak:26.0` pulls and starts, the realm import works, Keycloak keeps the user ids we set (`sub` equals `users.id`), the audience mapper puts `lab-api` in `aud`, the password grant returns a token, and the issuer is exactly `http://127.0.0.1:47103/realms/lab`. The sandbox this lab was written in had no Docker daemon, so the first live run was yours. Still untested: signing in to the Keycloak admin console with `admin`/`admin` (the `KC_BOOTSTRAP_ADMIN_*` variable names), which only the optional stretch exercises use.

```sh
git switch feat/lab-02-access        # the tip: ports isolated, 138 tests
just db-up && just migrate && just seed
just idp-up                      # first run downloads the image; waits for "idp ready"
export LAB_TOKEN=$(just token alice)
```

First, look inside the token. The middle part is plain base64:

```sh
echo "$LAB_TOKEN" | python3 -c 'import sys,json,base64; p=sys.stdin.read().split(".")[1]; p+="="*(-len(p)%4); print(json.dumps(json.loads(base64.urlsafe_b64decode(p)),indent=2))'
```

Check four things: `iss` is exactly `http://127.0.0.1:47103/realms/lab`, `aud` contains `lab-api`, `sub` is `aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa`, and `exp` is about five minutes after `iat`. Then run the API in a second terminal and use it:

```sh
just api-dev                                   # second terminal (API on port 47101)
uv run lab whoami                              # alice, groups: eng, sales
uv run lab docs list
LAB_TOKEN=$(just token carol) uv run lab docs list     # carol: Sales plan only
LAB_TOKEN=$(just token erin) uv run lab docs create "x" --group eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee
# Error: HTTP 403 - Your role in that group is read-only (viewer)
curl -s -H "X-User-Id: aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa" http://127.0.0.1:47101/me
# {"detail":"Missing bearer token"}   <- the forged header no longer works
curl -s http://127.0.0.1:47101/me -H "Authorization: Bearer not.a.jwt"
# {"detail":"Invalid or expired token"}
```

Provenance still works, and now its "actor" is a verified identity, not a typed one. Note that `just seed` resets the database: it runs `TRUNCATE users, groups, memberships, documents CASCADE`, and because `provenance_events` references `users`, the CASCADE clears the provenance log too. Events from earlier labs are gone after any reseed (this surprised us on the first real run). Record fresh ones:

```sh
LAB_TOKEN=$(just token bob) uv run lab provenance record-commit HEAD --repo /tmp/prov-demo
LAB_TOKEN=$(just token bob) uv run lab provenance trace trc_20261212_demo
# the event ends "by bbbbbbbb-...": the actor is bob because bob's token said so,
# while the commit's git author (Agent Bot) is stored only as descriptive payload
```

`/tmp/prov-demo` is the demo repo from Lab 01.5 step 6; if macOS cleared it, recreate it there first. Append-only protects the log from the API role (`app_user` has no `UPDATE` or `DELETE`), not from the database owner: an admin can still truncate it, which is what the dev seed does. A production log would never be reseeded, and tamper evidence against an admin is the hash-chain stretch exercise in Lab 01.5.

Stop the IdP when you are done: `just idp-down`.

### Troubleshooting

| Symptom                                           | Likely cause and fix                                                                                                                         |
| ------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `401 Invalid or expired token` with a fresh token | The API log has the reason (`rejected token: ...`). "Issuer mismatch" means the host differs: use `127.0.0.1` everywhere, never `localhost`. |
| log says `Audience doesn't match`                 | The audience mapper did not apply. Decode the token: `aud` must contain `lab-api`. Report the decoded claims.                                |
| `sub` is not `aaaaaaaa-...`                       | The realm import did not keep our user ids. Report it; the fix is a one-user-id mapping column, not a code change in the API.                |
| `just idp-up` times out                           | First start is slow (tens of seconds, more while the image downloads). `docker compose -p dev-workflow-lab logs idp` shows why.              |
| `Account is not fully set up` from `just token`   | Keycloak 24+ requires email, first and last name on users. The realm has them; report if you still see it.                                   |
| port 47103 already in use                         | Another container owns it: `just ports`. Same recipe as the port 8000 clash.                                                                 |
| `connection refused` from the API to the JWKS URL | The IdP is not up yet. The API starts without it (keys are fetched lazily) but every request fails with 401 until it is reachable.           |

## Complexity

- **Per request:** one signature verification (RSA-2048, tens of microseconds) plus decoding a few hundred bytes of JSON: O(n) in token length, effectively constant. No network call to the IdP.
- **Key fetch:** keys are cached for five minutes, plus one refetch when a token names a key id we have not seen (key rotation). Space is O(k) for k published keys, usually one or two.
- **Database:** unchanged from Lab 01. Authentication adds no query. The viewer 403 adds one indexed primary-key lookup, only when a write is already being refused.
- **Trade-off to know:** a verified token stays valid until `exp`. A disabled user keeps access for up to five minutes. Short lifetimes are the lab's answer; revocation lists are the heavy answer and are not necessary here.

## Must, and not necessary

**Must:**

- Verify signature, issuer, audience and expiry, with an algorithm allow-list. Each is a separate way to be wrong.
- Keep the unverified header mode off by default and out of the contract.
- Never log or return the reason a token was rejected to the caller. Log it server side.
- Keep authorization in one place. Here that is Postgres, so the IdP never learns your document rules.

**Not necessary yet:**

- Syncing groups and roles from the IdP into the database, or reading a `groups` claim. The matrix is seeded in SQL and works.
- Just-in-time user provisioning (creating a `users` row on first login). We need it the day real people sign up, not before.
- A full policy engine such as OPA or Cedar for attribute-based rules. RLS plus roles covers every case in the matrix. Revisit when a rule needs data that is not in Postgres.
- Refresh tokens and revocation in the lab CLI.

**Better or existing solutions to know about:**

- **PyJWT's `PyJWKClient`**, used here, instead of hand-rolling key caching and rotation. Never write your own JWT verification.
- **Device authorization flow** for real command-line tools. `just token` uses the password grant, acceptable for throwaway lab users with a dev password, wrong for anything real because the password passes through the tool.
- **Authorization code flow with PKCE** for the web app in Lab 04.
- **An edge proxy that authenticates** (oauth2-proxy, an API gateway) when many services need the same check. One service does not.
- **Zitadel**, if Keycloak's footprint is a problem. Because the API only needs an issuer, an audience and a JWKS URL, switching is configuration (`LAB_OIDC_ISSUER`, `LAB_OIDC_JWKS_URL`), not code.

## Optional stretch exercises

1. **Key rotation.** Write a test where the resolver first returns key A, then a token signed by key B arrives and the resolver is refreshed once. Mutation: remove the refresh and watch it fail.
2. **A `groups` claim.** In the Keycloak admin console (`http://127.0.0.1:47103`, admin/admin) add a group mapper, decode a token, and compare with `lab whoami`. Then decide, in writing, why the database should or should not trust it.
3. **Swap the IdP.** Stand up Zitadel next to Keycloak, point `LAB_OIDC_ISSUER` and `LAB_OIDC_JWKS_URL` at it, and see which tests of yours would need to change. Expect none.
4. **Pagination index.** The follow-up from Lab 01: add a `(created_at DESC, id DESC)` index in migration `0004`, and use `EXPLAIN` to show the plan changes.

## Report back

Paste: the red and green counts for each of steps 1 to 5 (and 138 at the tip), the mutation results that differ from the tables above, the decoded token claims from step 6, the output of the `erin` 403, the two `curl` lines, and anything in Troubleshooting you hit. If `just idp-up` fails, paste the last 30 lines of `docker compose -p dev-workflow-lab logs idp`.
