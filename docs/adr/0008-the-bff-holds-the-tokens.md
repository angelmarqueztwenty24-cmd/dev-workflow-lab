# 0008: a backend for frontend holds the tokens

Status: Accepted (Lab 04)

## Context

Lab 05 adds a browser app. The API (Lab 02) accepts only bearer access tokens from Keycloak. The question is where those tokens live. Whatever JavaScript runs in the page can read anything the page can read, so a token in `localStorage`, in memory or in a non-HttpOnly cookie is one cross-site scripting bug away from theft, and a stolen refresh token outlives the tab.

## Options

| Option                                                                                | Strength                                                                     | Weakness here                                                                                                                         |
| ------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| SPA does the OIDC flow itself (public client, token in page)                          | no extra server; the current default of many tutorials                       | tokens reachable by any script in the page; refresh tokens in the browser need rotation and still leak on XSS                         |
| **BFF: a small server does the flow, the browser gets only an opaque session cookie** | tokens never reach the browser; one place for refresh, CSRF and allowlisting | one more process to run; sessions are server state                                                                                    |
| Reverse proxy with an OIDC module (oauth2-proxy, Envoy filter)                        | existing, maintained, no code                                                | good for gating a site; weaker as a place to grow API-specific rules (allowlist, per-route CSRF), and hides the flow we want to learn |

Current IETF guidance for browser-based apps (the OAuth 2.0 for Browser-Based Apps draft) names the BFF as the most secure pattern. We chose the middle row and wrote it by hand once, because the details are the lesson. For production, compare it with oauth2-proxy or your gateway's OIDC support before owning it.

## Decision

`apps/bff` (Hono, TypeScript) is a confidential OIDC client, `lab-bff`, using the authorization code flow with PKCE (S256):

- `GET /auth/login` makes a random `state` and a PKCE verifier, keeps them server-side, and redirects to Keycloak with the S256 challenge. The state works once and expires after ten minutes.
- `GET /auth/callback` consumes the state, swaps the code (with the verifier and the client secret) at the token endpoint, checks the ID token's issuer and audience, creates a **new** session (never reusing an id the browser sent: session fixation) and sets `lab_session`: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Secure` when configured.
- Tokens stay in an in-memory session store. The browser never sees an access, refresh or ID token.
- `/api/*` is an allowlist (documents, provenance, `/me`; ids limited to letters, digits, `_` and `-`). The BFF drops the browser's `cookie` and `authorization` headers, adds `Authorization: Bearer`, and drops the upstream `set-cookie`.
- Writes need a custom header (`X-Requested-With`). A cross-site form or image cannot send one, and a cross-origin script needs CORS permission to, so its presence proves the request came from our own page. `SameSite=Lax` is the second layer.
- The access token is refreshed 30 seconds before it expires, one refresh at a time per session (refresh tokens may rotate). A failed refresh ends the session.
- `POST /auth/logout` clears the session. It is a POST with the CSRF header so a link or image cannot sign someone out.

The Keycloak client allows only the standard flow, with PKCE enforced by the IdP, a single redirect URI, no password grant and no service account. It carries the same `lab-api` audience mapper as `lab-cli`.

## Consequences

- The API is unchanged: it still validates bearer tokens. The CLI keeps its own public client.
- Sessions live in process memory. A restart signs everyone out; several replicas need a shared store (Redis) or sticky routing. Fine for the lab, a real step for production.
- The dev client secret `lab-bff-dev-secret` is committed on purpose, like the lab user passwords. Real deployments set `LAB_BFF_CLIENT_SECRET` from a secret store.
- Live login can be checked only against a running Keycloak (`just idp-up`). The unit tests use a fake IdP, which proves our side of the protocol (PKCE, state, cookies, proxy rules) but not Keycloak's configuration beyond what the JSON tests assert.
- RP-initiated logout (ending the Keycloak session too) is not done yet; logout here ends the BFF session only.

## Revisit when

- There is more than one BFF process: shared session store.
- Several clients need aggregated data: consider GraphQL in the BFF (not before).
- A gateway already terminates OIDC for you: drop this code and keep the allowlist idea.
