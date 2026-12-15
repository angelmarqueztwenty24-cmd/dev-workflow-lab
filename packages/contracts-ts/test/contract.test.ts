// The TypeScript side of the contract (contracts first, ADR 0001).
//
// The API's OpenAPI document is the source of truth. This package holds types generated from it
// and a small typed client. Two things are tested: the generated file is not stale, and the
// client does what a browser-facing service needs (bearer token, typed results).

import { execFileSync } from "node:child_process";
import { mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { createApiClient } from "../src/index.ts";

const root = fileURLToPath(new URL("..", import.meta.url));

describe("generated types", () => {
  it("match what the generator produces from openapi.json today (no drift)", () => {
    const out = join(mkdtempSync(join(tmpdir(), "contracts-")), "schema.d.ts");
    execFileSync(
      join(root, "node_modules/.bin/openapi-typescript"),
      [join(root, "../contracts/openapi.json"), "-o", out],
      { stdio: "pipe" },
    );
    const committed = readFileSync(join(root, "src/schema.d.ts"), "utf8");
    expect(readFileSync(out, "utf8")).toBe(committed);
  });

  it("describe the endpoints the BFF and web app rely on", () => {
    const committed = readFileSync(join(root, "src/schema.d.ts"), "utf8");
    for (const path of ['"/documents"', '"/documents/{document_id}"', '"/me"', '"/health"']) {
      expect(committed).toContain(path);
    }
  });
});

describe("typed client", () => {
  function recordingFetch(body: unknown, status = 200) {
    const calls: Request[] = [];
    const fetchImpl = async (input: Request) => {
      calls.push(input);
      return new Response(JSON.stringify(body), {
        status,
        headers: { "content-type": "application/json" },
      });
    };
    return { calls, fetchImpl };
  }

  it("sends the access token as a bearer token", async () => {
    const { calls, fetchImpl } = recordingFetch({ user_id: "u", groups: [] });
    const api = createApiClient({
      baseUrl: "http://api.test",
      token: () => "tok-123",
      fetch: fetchImpl,
    });
    await api.GET("/me");
    expect(calls[0]?.headers.get("authorization")).toBe("Bearer tok-123");
  });

  it("sends no authorization header when there is no token", async () => {
    const { calls, fetchImpl } = recordingFetch({ status: "ok" });
    const api = createApiClient({ baseUrl: "http://api.test", fetch: fetchImpl });
    await api.GET("/health");
    expect(calls[0]?.headers.has("authorization")).toBe(false);
  });

  it("puts query parameters on the URL and returns typed data", async () => {
    const page = { items: [], next_cursor: null };
    const { calls, fetchImpl } = recordingFetch(page);
    const api = createApiClient({ baseUrl: "http://api.test", token: () => "t", fetch: fetchImpl });
    const { data } = await api.GET("/documents", { params: { query: { limit: 5, q: "plan" } } });
    expect(new URL(calls[0]?.url ?? "").search).toBe("?limit=5&q=plan");
    expect(data?.items).toEqual([]);
    expect(data?.next_cursor).toBeNull();
  });

  it("fills in path parameters", async () => {
    const { calls, fetchImpl } = recordingFetch({ detail: "nope" }, 404);
    const api = createApiClient({ baseUrl: "http://api.test", token: () => "t", fetch: fetchImpl });
    const { error } = await api.GET("/documents/{document_id}", {
      params: { path: { document_id: "11111111-1111-4111-8111-111111111111" } },
    });
    expect(new URL(calls[0]?.url ?? "").pathname).toBe(
      "/documents/11111111-1111-4111-8111-111111111111",
    );
    expect(error).toBeDefined();
  });
});
