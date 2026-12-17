import { HttpResponse, http } from "msw";
import { describe, expect, it } from "vitest";
import { server } from "@/test/server.ts";
import { api, unwrap } from "./api.ts";
import { createQueryClient } from "./query-client.ts";

async function run(status: number) {
  let calls = 0;
  server.use(
    http.get("*/api/me", () => {
      calls += 1;
      return status === 200
        ? HttpResponse.json({ user_id: "u", groups: [] })
        : HttpResponse.json({ detail: "x" }, { status });
    }),
  );
  const client = createQueryClient({ retryDelay: 0 });
  await client
    .fetchQuery({ queryKey: ["me"], queryFn: async () => unwrap(await api.GET("/me")) })
    .catch(() => undefined);
  return calls;
}

describe("the query client", () => {
  it("does not retry client errors such as 401, 403 and 404", async () => {
    expect(await run(401)).toBe(1);
    expect(await run(403)).toBe(1);
    expect(await run(404)).toBe(1);
  });

  it("retries server errors up to twice", async () => {
    expect(await run(503)).toBe(3);
  });

  it("does not refetch just because the window regained focus", () => {
    expect(createQueryClient().getDefaultOptions().queries?.refetchOnWindowFocus).toBe(false);
  });
});
