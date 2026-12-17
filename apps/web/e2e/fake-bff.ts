/**
 * A stand-in for the BFF, only for the browser tests. It speaks the same two dialects the real
 * one does: /auth/* (sign in, sign out) and /api/* (the allowlisted API). Responses are typed
 * with the generated contract, so if the API's shape changes, this file stops compiling.
 *
 * Why fake it: the browser tests then need no Keycloak, no Postgres and no containers, so they
 * run anywhere in seconds. The real stack is covered by the manual run in the lab guide.
 */

import { serve } from "@hono/node-server";
import type { components } from "@lab/contracts";
import { Hono } from "hono";
import { deleteCookie, getCookie, setCookie } from "hono/cookie";

type Doc = components["schemas"]["Document"];
type Me = components["schemas"]["Me"];
type Event = components["schemas"]["ProvenanceEvent"];

const ENG = "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee";
const SALES = "55555555-5555-4555-8555-555555555555";
const ALICE = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const BOB = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";
const me: Me = {
  user_id: ALICE,
  groups: [
    { id: ENG, name: "eng" },
    { id: SALES, name: "sales" },
  ],
};

const stamp = "2026-12-14T10:00:00Z";
const docs: Doc[] = [
  ["Alice draft", ALICE, null],
  ["Eng retro", BOB, ENG],
  ["Sales plan", ALICE, SALES],
  ["Eng roadmap", ALICE, ENG],
].map(([title, owner, group], i) => ({
  id: `d0c00000-0000-4000-8000-${String(i + 1).padStart(12, "0")}`,
  owner_id: owner as string,
  group_id: group as string | null,
  title: title as string,
  body: `Body of ${title}.`,
  created_at: stamp,
  updated_at: stamp,
}));

const kinds: Event["kind"][] = [
  "run_started",
  "commit",
  "pr_opened",
  "review_approved",
  "ci_passed",
  "deployed",
];
const events: Event[] = kinds.map((kind, i) => ({
  id: `e0000000-0000-4000-8000-${String(i + 1).padStart(12, "0")}`,
  trace_id: "trc_demo_one",
  task_id: "ENG-482",
  kind,
  actor_id: i === 3 || i === 5 ? BOB : ALICE,
  base_sha: null,
  head_sha: i === 1 || i === 2 ? "3b9e44a1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7" : null,
  payload: {},
  occurred_at: `2026-12-14T09:${String(i * 10).padStart(2, "0")}:00Z`,
}));

export function createFakeBff() {
  const app = new Hono();
  let nextId = 100;
  const signedIn = (cookie: string | undefined) => cookie === "e2e";

  app.get("/auth/login", (c) => {
    setCookie(c, "lab_session", "e2e", { httpOnly: true, sameSite: "Lax", path: "/" });
    const returnTo = c.req.query("returnTo") ?? "/";
    return c.redirect(returnTo.startsWith("/") && !returnTo.startsWith("//") ? returnTo : "/");
  });
  app.post("/auth/logout", (c) => {
    deleteCookie(c, "lab_session", { path: "/" });
    return c.body(null, 204);
  });

  app.use("/api/*", async (c, next) => {
    if (!signedIn(getCookie(c, "lab_session"))) return c.json({ detail: "Not signed in" }, 401);
    if (c.req.method !== "GET" && !c.req.header("x-requested-with")) {
      return c.json({ detail: "Missing CSRF header" }, 403);
    }
    await next();
  });
  app.get("/api/me", (c) => c.json(me));
  app.get("/api/documents", (c) => {
    const q = c.req.query("q")?.toLowerCase();
    const items = docs.filter(
      (d) => !q || d.title.toLowerCase().includes(q) || d.body.toLowerCase().includes(q),
    );
    return c.json({ items, next_cursor: null });
  });
  app.post("/api/documents", async (c) => {
    const body = (await c.req.json()) as { title: string; body?: string; group_id?: string | null };
    const created: Doc = {
      id: `d0c00000-0000-4000-8000-${String(nextId++).padStart(12, "0")}`,
      owner_id: ALICE,
      group_id: body.group_id ?? null,
      title: body.title,
      body: body.body ?? "",
      created_at: stamp,
      updated_at: stamp,
    };
    docs.unshift(created);
    return c.json(created, 201);
  });
  app.patch("/api/documents/:id", async (c) => {
    const found = docs.find((d) => d.id === c.req.param("id"));
    if (!found) return c.json({ detail: "Not found" }, 404);
    const body = (await c.req.json()) as { title?: string; body?: string };
    if (body.title != null) found.title = body.title;
    if (body.body != null) found.body = body.body;
    return c.json(found);
  });
  app.delete("/api/documents/:id", (c) => {
    const index = docs.findIndex((d) => d.id === c.req.param("id"));
    if (index < 0) return c.json({ detail: "Not found" }, 404);
    docs.splice(index, 1);
    return c.body(null, 204);
  });
  app.get("/api/provenance", (c) =>
    c.json(events.filter((e) => e.trace_id === c.req.query("trace_id"))),
  );
  return app;
}

if (process.argv[1]?.endsWith("fake-bff.ts")) {
  const port = Number(process.env.E2E_BFF_PORT ?? 47196);
  serve({ fetch: createFakeBff().fetch, hostname: "127.0.0.1", port });
  console.log(`fake bff on http://127.0.0.1:${port}`);
}
