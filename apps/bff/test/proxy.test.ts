import { describe, expect, it } from "vitest";
import { createApp } from "../src/app.ts";
import { config, fakeIdp, newStore } from "./helpers.ts";

interface Call {
  url: string;
  method: string;
  headers: Headers;
  body?: string;
}

function setup(opts: { expiresInMs?: number; refreshFails?: boolean } = {}) {
  const idp = fakeIdp();
  let now = 1_000_000;
  const store = newStore(() => now);
  const apiCalls: Call[] = [];
  let apiStatus = 200;

  const fetchFn: typeof fetch = async (input, init) => {
    const url = typeof input === "string" ? input : (input as Request).url;
    if (url.startsWith(config.apiBaseUrl)) {
      apiCalls.push({
        url,
        method: init?.method ?? "GET",
        headers: new Headers(init?.headers),
        body: init?.body ? String(init.body) : undefined,
      });
      return new Response(JSON.stringify({ ok: true, sub: "alice" }), {
        status: apiStatus,
        headers: { "content-type": "application/json", "set-cookie": "upstream=1; Path=/" },
      });
    }
    return idp.fetch(input, init);
  };

  const app = createApp({ config, store, fetch: fetchFn, now: () => now });
  const id = store.create({
    sub: "alice",
    tokens: {
      accessToken: "access-old",
      refreshToken: "refresh-old",
      expiresAt: now + (opts.expiresInMs ?? 300_000),
    },
  });
  if (opts.refreshFails) idp.failToken = true;
  const cookie = `lab_session=${id}`;
  return {
    app,
    store,
    idp,
    apiCalls,
    id,
    cookie,
    setApiStatus: (s: number) => {
      apiStatus = s;
    },
    advance: (ms: number) => {
      now += ms;
    },
  };
}

describe("GET /auth/me", () => {
  it("answers 401 with no session", async () => {
    const { app, apiCalls } = setup();
    expect((await app.request("/auth/me")).status).toBe(401);
    expect(apiCalls).toHaveLength(0);
  });

  it("asks the API /me with the session's bearer token", async () => {
    const { app, apiCalls, cookie } = setup();
    const res = await app.request("/auth/me", { headers: { cookie } });
    expect(res.status).toBe(200);
    expect(apiCalls[0]?.url).toBe(`${config.apiBaseUrl}/me`);
    expect(apiCalls[0]?.headers.get("authorization")).toBe("Bearer access-old");
  });

  it("answers 401 for an unknown session id", async () => {
    const { app } = setup();
    expect(
      (await app.request("/auth/me", { headers: { cookie: "lab_session=nope" } })).status,
    ).toBe(401);
  });
});

describe("/api/* proxy", () => {
  it("answers 401 with no session", async () => {
    const { app, apiCalls } = setup();
    expect((await app.request("/api/documents")).status).toBe(401);
    expect(apiCalls).toHaveLength(0);
  });

  it("forwards allowed paths with the bearer token and keeps the query string", async () => {
    const { app, apiCalls, cookie } = setup();
    const res = await app.request("/api/documents?limit=5", { headers: { cookie } });
    expect(res.status).toBe(200);
    expect(apiCalls[0]?.url).toBe(`${config.apiBaseUrl}/documents?limit=5`);
    expect(apiCalls[0]?.headers.get("authorization")).toBe("Bearer access-old");
  });

  it("strips the browser's cookie and authorization before calling the API", async () => {
    const { app, apiCalls, cookie } = setup();
    await app.request("/api/documents", {
      headers: { cookie, authorization: "Bearer forged" },
    });
    expect(apiCalls[0]?.headers.get("cookie")).toBeNull();
    expect(apiCalls[0]?.headers.get("authorization")).toBe("Bearer access-old");
  });

  it("drops the upstream set-cookie so API state cannot leak into the browser", async () => {
    const { app, cookie } = setup();
    const res = await app.request("/api/documents", { headers: { cookie } });
    expect(res.headers.get("set-cookie")).toBeNull();
  });

  it("passes the API's status and body through", async () => {
    const { app, cookie, setApiStatus } = setup();
    setApiStatus(404);
    const res = await app.request("/api/documents/abc", { headers: { cookie } });
    expect(res.status).toBe(404);
    expect(await res.json()).toEqual({ ok: true, sub: "alice" });
  });

  it("refuses paths outside the allowlist without calling the API", async () => {
    const { app, apiCalls, cookie } = setup();
    for (const path of [
      "/api/admin",
      "/api/documents/a%2fb",
      "/api/documents/%2e%2e",
      "/api/%2e%2e/health",
      "/api/documents/x/y",
    ]) {
      const res = await app.request(path, { headers: { cookie } });
      expect(res.status, path).toBe(404);
    }
    expect(apiCalls).toHaveLength(0);
  });

  it("requires the CSRF header on writes and forwards the body when present", async () => {
    const { app, apiCalls, cookie } = setup();
    const noHeader = await app.request("/api/documents", {
      method: "POST",
      headers: { cookie, "content-type": "application/json" },
      body: JSON.stringify({ title: "t" }),
    });
    expect(noHeader.status).toBe(403);
    expect(apiCalls).toHaveLength(0);

    const ok = await app.request("/api/documents", {
      method: "POST",
      headers: { cookie, "content-type": "application/json", "x-requested-with": "lab" },
      body: JSON.stringify({ title: "t" }),
    });
    expect(ok.status).toBe(200);
    expect(apiCalls[0]?.method).toBe("POST");
    expect(apiCalls[0]?.body).toBe(JSON.stringify({ title: "t" }));
  });

  it("refreshes an access token that is about to expire, once, and stores the new one", async () => {
    const { app, apiCalls, cookie, idp, store, id } = setup({ expiresInMs: 10_000 });
    idp.nextTokens = { access_token: "access-new", refresh_token: "refresh-new", expires_in: 300 };
    await app.request("/api/documents", { headers: { cookie } });
    const refresh = idp.tokenRequests.at(-1);
    expect(refresh?.get("grant_type")).toBe("refresh_token");
    expect(refresh?.get("refresh_token")).toBe("refresh-old");
    expect(refresh?.get("client_secret")).toBe(config.clientSecret);
    expect(apiCalls[0]?.headers.get("authorization")).toBe("Bearer access-new");
    expect(store.get(id)?.tokens.refreshToken).toBe("refresh-new");

    await app.request("/api/documents", { headers: { cookie } });
    expect(idp.tokenRequests.filter((f) => f.get("grant_type") === "refresh_token")).toHaveLength(
      1,
    );
  });

  it("does not refresh a token with plenty of time left", async () => {
    const { app, cookie, idp } = setup({ expiresInMs: 300_000 });
    await app.request("/api/documents", { headers: { cookie } });
    expect(idp.tokenRequests).toHaveLength(0);
  });

  it("ends the session and answers 401 when the refresh fails", async () => {
    const { app, cookie, apiCalls, store, id } = setup({ expiresInMs: 1_000, refreshFails: true });
    const res = await app.request("/api/documents", { headers: { cookie } });
    expect(res.status).toBe(401);
    expect(apiCalls).toHaveLength(0);
    expect(store.get(id)).toBeUndefined();
  });

  it("coalesces concurrent refreshes into one call", async () => {
    const { app, cookie, idp } = setup({ expiresInMs: 1_000 });
    idp.nextTokens = { access_token: "access-new", refresh_token: "refresh-new", expires_in: 300 };
    await Promise.all([
      app.request("/api/documents", { headers: { cookie } }),
      app.request("/api/documents", { headers: { cookie } }),
      app.request("/api/documents", { headers: { cookie } }),
    ]);
    expect(idp.tokenRequests.filter((f) => f.get("grant_type") === "refresh_token")).toHaveLength(
      1,
    );
  });
});
