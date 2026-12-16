import { HttpResponse, http } from "msw";
import { describe, expect, it } from "vitest";
import { server } from "@/test/server.ts";
import { ApiError, api, CSRF_HEADER, UnauthorizedError, unwrap } from "./api.ts";

function record() {
  const seen: { method: string; url: string; headers: Headers }[] = [];
  server.use(
    http.all("*/api/*", ({ request }) => {
      seen.push({
        method: request.method,
        url: new URL(request.url).pathname,
        headers: request.headers,
      });
      return request.method === "DELETE"
        ? new HttpResponse(null, { status: 204 })
        : HttpResponse.json({ items: [], next_cursor: null });
    }),
  );
  return seen;
}

describe("the API client", () => {
  it("calls the same-origin /api prefix and never sends an Authorization header", async () => {
    const seen = record();
    await api.GET("/documents");
    expect(seen[0]?.url).toBe("/api/documents");
    expect(seen[0]?.headers.get("authorization")).toBeNull();
  });

  it("does not send the CSRF header on reads", async () => {
    const seen = record();
    await api.GET("/documents");
    expect(seen[0]?.headers.get(CSRF_HEADER)).toBeNull();
  });

  it("sends the CSRF header on every write", async () => {
    const seen = record();
    await api.POST("/documents", { body: { title: "t", body: "" } });
    await api.PATCH("/documents/{document_id}", {
      params: { path: { document_id: "x" } },
      body: { title: "u" },
    });
    await api.DELETE("/documents/{document_id}", { params: { path: { document_id: "x" } } });
    expect(seen.map((s) => s.method)).toEqual(["POST", "PATCH", "DELETE"]);
    for (const s of seen) expect(s.headers.get(CSRF_HEADER), s.method).toBeTruthy();
  });
});

describe("unwrap", () => {
  it("returns the data of a successful call", async () => {
    record();
    const page = unwrap(await api.GET("/documents"));
    expect(page).toEqual({ items: [], next_cursor: null });
  });

  it("returns undefined for 204 No Content", async () => {
    record();
    const out = unwrap(
      await api.DELETE("/documents/{document_id}", { params: { path: { document_id: "x" } } }),
    );
    expect(out).toBeUndefined();
  });

  it("turns 401 into UnauthorizedError", async () => {
    server.use(http.get("*/api/me", () => HttpResponse.json({ detail: "no" }, { status: 401 })));
    await expect(async () => unwrap(await api.GET("/me"))).rejects.toBeInstanceOf(
      UnauthorizedError,
    );
  });

  it("uses the API's detail text for other errors and keeps the status", async () => {
    server.use(
      http.get("*/api/documents", () =>
        HttpResponse.json({ detail: "Forbidden here" }, { status: 403 }),
      ),
    );
    const error = await (async () => unwrap(await api.GET("/documents")))().catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).not.toBeInstanceOf(UnauthorizedError);
    expect(error.status).toBe(403);
    expect(error.message).toBe("Forbidden here");
  });

  it("reads the first message out of a 422 validation error", async () => {
    server.use(
      http.post("*/api/documents", () =>
        HttpResponse.json(
          {
            detail: [
              { loc: ["body", "title"], msg: "String should have at least 1 character", type: "x" },
            ],
          },
          { status: 422 },
        ),
      ),
    );
    const error = await (async () =>
      unwrap(await api.POST("/documents", { body: { title: "", body: "" } })))().catch((e) => e);
    expect(error.status).toBe(422);
    expect(error.message).toBe("title: String should have at least 1 character");
  });

  it("falls back to a plain sentence when the body is not JSON", async () => {
    server.use(http.get("*/api/documents", () => new HttpResponse("boom", { status: 500 })));
    const error = await (async () => unwrap(await api.GET("/documents")))().catch((e) => e);
    expect(error.status).toBe(500);
    expect(error.message).toBe("The server had a problem (500). Try again.");
  });

  it("explains a network failure without leaking internals", async () => {
    server.use(http.get("*/api/documents", () => HttpResponse.error()));
    const error = await (async () => unwrap(await api.GET("/documents")))().catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(0);
    expect(error.message).toBe("Cannot reach the server. Check your connection.");
  });
});
