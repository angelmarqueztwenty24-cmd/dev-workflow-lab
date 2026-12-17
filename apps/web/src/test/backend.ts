import { HttpResponse, http } from "msw";
import { alice, type Doc, type Me, type ProvenanceEvent } from "./fixtures.ts";
import { server } from "./server.ts";

export interface Call {
  method: string;
  path: string;
  search: string;
  headers: Headers;
  body?: unknown;
}

interface Init {
  me?: Me | null;
  docs?: Doc[];
  events?: ProvenanceEvent[];
  pageSize?: number;
}

/**
 * An in-memory stand-in for the API behind the BFF, shaped like the real one (cursor paging,
 * `q` search, 403 on a group you cannot write to, FastAPI's 422 detail). Tests read `calls` to
 * see exactly what the page sent, and set `failNext` to make the next matching call fail.
 */
export function mockBackend(init: Init = {}) {
  const me = init.me === undefined ? alice : init.me;
  const state = {
    me,
    docs: [...(init.docs ?? [])],
    events: init.events ?? [],
    calls: [] as Call[],
    deniedGroups: new Set<string>(),
    failNext: undefined as { method: string; status: number; detail: string } | undefined,
    nextId: 1000,
  };
  const pageSize = init.pageSize ?? 50;

  function record(request: Request, body?: unknown) {
    const url = new URL(request.url);
    state.calls.push({
      method: request.method,
      path: url.pathname,
      search: url.search,
      headers: request.headers,
      body,
    });
  }

  function failure(method: string) {
    const f = state.failNext;
    if (f && f.method === method) {
      state.failNext = undefined;
      return HttpResponse.json({ detail: f.detail }, { status: f.status });
    }
    return undefined;
  }

  const signedOut = () => HttpResponse.json({ detail: "Not signed in" }, { status: 401 });

  server.use(
    http.get("*/api/me", ({ request }) => {
      record(request);
      return state.me ? HttpResponse.json(state.me) : signedOut();
    }),
    http.get("*/api/documents", ({ request }) => {
      record(request);
      if (!state.me) return signedOut();
      const failed = failure("GET");
      if (failed) return failed;
      const url = new URL(request.url);
      const q = url.searchParams.get("q")?.toLowerCase();
      const start = Number(url.searchParams.get("after") ?? 0);
      const limit = Number(url.searchParams.get("limit") ?? pageSize);
      const size = Math.min(limit, pageSize);
      const matching = state.docs.filter(
        (d) => !q || d.title.toLowerCase().includes(q) || d.body.toLowerCase().includes(q),
      );
      const items = matching.slice(start, start + size);
      const more = start + size < matching.length;
      return HttpResponse.json({ items, next_cursor: more ? String(start + size) : null });
    }),
    http.post("*/api/documents", async ({ request }) => {
      const body = (await request.json()) as {
        title: string;
        body?: string;
        group_id?: string | null;
      };
      record(request, body);
      if (!state.me) return signedOut();
      const failed = failure("POST");
      if (failed) return failed;
      if (!body.title.trim()) {
        return HttpResponse.json(
          {
            detail: [
              { loc: ["body", "title"], msg: "String should have at least 1 character", type: "x" },
            ],
          },
          { status: 422 },
        );
      }
      if (body.group_id && state.deniedGroups.has(body.group_id)) {
        return HttpResponse.json({ detail: "You may only read in that group." }, { status: 403 });
      }
      const now = "2026-12-15T12:00:00Z";
      const created: Doc = {
        id: `d0c00000-0000-4000-8000-${String(state.nextId++).padStart(12, "0")}`,
        owner_id: state.me.user_id,
        group_id: body.group_id ?? null,
        title: body.title,
        body: body.body ?? "",
        created_at: now,
        updated_at: now,
      };
      state.docs.unshift(created);
      return HttpResponse.json(created, { status: 201 });
    }),
    http.patch("*/api/documents/:id", async ({ request, params }) => {
      const body = (await request.json()) as { title?: string | null; body?: string | null };
      record(request, body);
      if (!state.me) return signedOut();
      const failed = failure("PATCH");
      if (failed) return failed;
      const found = state.docs.find((d) => d.id === params.id);
      if (!found) return HttpResponse.json({ detail: "Not found" }, { status: 404 });
      if (found.owner_id !== state.me.user_id) {
        return HttpResponse.json({ detail: "Only the owner can change this." }, { status: 403 });
      }
      if (body.title != null) found.title = body.title;
      if (body.body != null) found.body = body.body;
      found.updated_at = "2026-12-15T13:00:00Z";
      return HttpResponse.json(found);
    }),
    http.delete("*/api/documents/:id", ({ request, params }) => {
      record(request);
      if (!state.me) return signedOut();
      const failed = failure("DELETE");
      if (failed) return failed;
      const index = state.docs.findIndex((d) => d.id === params.id);
      if (index < 0) return HttpResponse.json({ detail: "Not found" }, { status: 404 });
      state.docs.splice(index, 1);
      return new HttpResponse(null, { status: 204 });
    }),
    http.get("*/api/provenance", ({ request }) => {
      record(request);
      if (!state.me) return signedOut();
      const failed = failure("GET");
      if (failed) return failed;
      const trace = new URL(request.url).searchParams.get("trace_id");
      return HttpResponse.json(state.events.filter((e) => e.trace_id === trace));
    }),
  );
  return state;
}
