# 0009: the web app is Vite, React, Tailwind and shadcn/ui, and it is the browser's only door

Status: Accepted (Lab 05)

## Context

Lab 04 gave us a backend for frontend (ADR 0008) that holds the tokens, and a typed client for the API. The browser app on top of it needs a build tool, a UI kit, a way to fetch and cache server data, routing, and tests at two levels (components and a real browser). It must also keep the one property ADR 0008 bought: the page never sees a token.

## Decisions

**1. Vite + React, not Next.js.** Next.js brings server rendering, its own routing and its own server runtime. We already have a server whose job is to hold sessions (the BFF) and a typed API behind it. A second server in front of the first would duplicate both and give the tokens two places to leak from. This is an internal console behind a login, so there is no search-engine or first-paint argument for server rendering. Vite gives a static bundle and a fast dev server. Revisit if a public, indexable page appears.

**2. The web app is the single origin; Vite proxies `/auth` and `/api` to the BFF.** The browser only ever talks to `http://127.0.0.1:47105`. The dev server forwards those two path prefixes to the BFF on 47104. Result: the session cookie is first-party, there is no CORS configuration to get wrong, and the BFF's redirect URIs are two exact strings (47105 and 47104, no wildcard). In production the same shape is a reverse proxy (or the BFF serving the built files), not a code change.

**3. Tailwind v4 + shadcn/ui, copied into the repo.** shadcn/ui is not a package: the component source is copied into `src/components/ui` and is ours to change. That suits a learning repo (you can read every line) and avoids a styling dependency that decides your upgrade schedule. The components sit on Radix primitives, which handle focus, keyboard and screen readers. `components.json` is committed so `pnpm dlx shadcn@latest add <name>` works on your machine. In the build sandbox the shadcn registry was unreachable, so the sixteen components in this lab were written by hand in the same shape (new-york style, neutral palette, CSS variables, dark mode by class). If you add one with the CLI, expect small cosmetic differences and review the diff.

**4. TanStack Query for server state; no global store.** Everything the app shows comes from the server, so what it needs is caching, loading and error states, invalidation and optimistic updates, which Query provides. Local UI state (an open dialog, the text in a box) stays in components. A client-side store like Redux or Zustand would copy server data into a second place that can disagree with the first. Policy lives in one file (`query-client.ts`): never retry a 4xx, retry other failures twice with backoff, no refetch on window focus, 30 seconds fresh.

**5. React Router in library mode.** Four routes. The framework mode (loaders, server rendering) solves problems we have chosen not to have.

**6. Tests at two levels, with different fakes.**

- Component and hook tests use Vitest, Testing Library and msw, which intercepts `fetch` at the network layer. The real client, real hooks and real components run; only the network answer is fake. Unmatched requests fail the test (`onUnhandledFrame: "error"`), so a forgotten endpoint cannot pass silently.
- Browser tests use Playwright against the real Vite dev server and a small fake BFF (`e2e/fake-bff.ts`) typed with the generated contract. They need no Keycloak, Postgres or containers. The real stack is checked by hand in the lab guide.

**7. Errors are a design element, not an afterthought.** The API client turns every failure into one of three things: a typed `UnauthorizedError` (401 means "signed out", which is an answer, not an error), an `ApiError` with a message a person can read, or a "cannot reach the server" error. The UI shows the server's own words when they are safe to show (a 403 reason, a 422 field message) and a plain sentence otherwise. Writes carry the CSRF header the BFF requires.

## Consequences

- The browser bundle is about 155 KB gzipped of JavaScript (React, the router, Query and the Radix primitives are most of it) and 7 KB of CSS at the end of this lab. Splitting routes into lazy chunks is the first lever if that ever matters.
- Two ports are now part of the repo's contract: 47105 (web) in `infra/ports.env`, and the e2e pair 47195 and 47196 that exist only while browser tests run. A test fails if a port outside 47100-47199 appears in a checked file.
- Optimistic delete means the row vanishes before the server answers and returns if the server refuses. That is a UX promise with a test, not an accident.
- Group membership and ownership are decided by the API (row-level security). The UI hides actions you cannot use (edit and delete only on your own documents), but that is courtesy, not security: the tests also show the server refusing.

## Alternatives considered

- **Next.js** (see 1). **Remix/React Router framework mode**, **SvelteKit** and **SolidStart**: all fine, none better for this job than the stack the author already knows.
- **MUI, Chakra, Mantine:** complete kits, but they own the styling system and its upgrades. shadcn/ui keeps the code in the repo.
- **SWR** instead of TanStack Query: smaller, but weaker on mutations and optimistic updates.
- **Cypress** instead of Playwright: workable; Playwright is faster to start, has first-class multi-browser and mobile emulation, and a built-in test runner.
- **Storybook:** useful once there is a design team and many components. Not yet.
