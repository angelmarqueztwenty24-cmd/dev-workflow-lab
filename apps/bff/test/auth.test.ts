import { describe, expect, it } from "vitest";
import { createApp } from "../src/app.ts";
import { config, cookieFrom, fakeIdp, idToken, newStore } from "./helpers.ts";

function setup() {
  const idp = fakeIdp();
  const store = newStore();
  const app = createApp({ config, store, fetch: idp.fetch });
  return { idp, store, app };
}

async function startLogin(
  app: ReturnType<typeof setup>["app"],
  idp: ReturnType<typeof fakeIdp>,
  q = "",
) {
  const res = await app.request(`/auth/login${q}`);
  const loc = new URL(res.headers.get("location") ?? "");
  idp.expectedChallenge = loc.searchParams.get("code_challenge") ?? undefined;
  return { res, loc, state: loc.searchParams.get("state") ?? "" };
}

describe("GET /auth/login", () => {
  it("redirects to the IdP with code flow, S256 PKCE, state and the BFF client", async () => {
    const { app, idp } = setup();
    const { res, loc } = await startLogin(app, idp);
    expect(res.status).toBe(302);
    expect(`${loc.origin}${loc.pathname}`).toBe(config.authorizationEndpoint);
    expect(loc.searchParams.get("response_type")).toBe("code");
    expect(loc.searchParams.get("client_id")).toBe("lab-bff");
    expect(loc.searchParams.get("redirect_uri")).toBe(config.redirectUri);
    expect(loc.searchParams.get("scope")).toContain("openid");
    expect(loc.searchParams.get("code_challenge_method")).toBe("S256");
    expect(loc.searchParams.get("code_challenge")).toMatch(/^[A-Za-z0-9_-]{43}$/);
    expect(loc.searchParams.get("state")).toMatch(/^[A-Za-z0-9_-]{43,}$/);
  });

  it("never puts the client secret or the verifier in the browser redirect", async () => {
    const { app, idp } = setup();
    const { loc } = await startLogin(app, idp);
    expect(loc.toString()).not.toContain(config.clientSecret);
    expect(loc.searchParams.has("code_verifier")).toBe(false);
  });

  it("uses a fresh state and challenge every time", async () => {
    const { app, idp } = setup();
    const a = await startLogin(app, idp);
    const b = await startLogin(app, idp);
    expect(a.state).not.toBe(b.state);
    expect(a.loc.searchParams.get("code_challenge")).not.toBe(
      b.loc.searchParams.get("code_challenge"),
    );
  });
});

describe("GET /auth/callback", () => {
  it("exchanges the code with the PKCE verifier and the client secret, then sets a session cookie", async () => {
    const { app, idp, store } = setup();
    const { state } = await startLogin(app, idp, "?returnTo=/documents");
    const res = await app.request(`/auth/callback?code=abc&state=${state}`);
    expect(res.status).toBe(302);
    expect(res.headers.get("location")).toBe("/documents");

    const form = idp.tokenRequests[0];
    expect(form?.get("grant_type")).toBe("authorization_code");
    expect(form?.get("code")).toBe("abc");
    expect(form?.get("redirect_uri")).toBe(config.redirectUri);
    expect(form?.get("client_id")).toBe("lab-bff");
    expect(form?.get("client_secret")).toBe(config.clientSecret);

    const cookie = cookieFrom(res);
    expect(cookie).toBeDefined();
    const id = cookie?.split("=")[1] ?? "";
    expect(store.get(id)?.sub).toBe("alice");
    expect(store.get(id)?.tokens.accessToken).toBe("access-1");
  });

  it("sets the cookie HttpOnly, SameSite=Lax, path / and never exposes a token to the browser", async () => {
    const { app, idp } = setup();
    const { state } = await startLogin(app, idp);
    const res = await app.request(`/auth/callback?code=abc&state=${state}`);
    const raw = res.headers.getSetCookie().find((c) => c.startsWith("lab_session=")) ?? "";
    expect(raw).toContain("HttpOnly");
    expect(raw).toContain("SameSite=Lax");
    expect(raw).toContain("Path=/");
    const everything = JSON.stringify([...res.headers.entries()]) + (await res.text());
    expect(everything).not.toContain("access-1");
    expect(everything).not.toContain("refresh-1");
  });

  it("marks the cookie Secure when configured", async () => {
    const idp = fakeIdp();
    const app = createApp({
      config: { ...config, cookieSecure: true },
      store: newStore(),
      fetch: idp.fetch,
    });
    const { state } = await startLogin(app, idp);
    const res = await app.request(`/auth/callback?code=abc&state=${state}`);
    const raw = res.headers.getSetCookie().find((c) => c.startsWith("lab_session=")) ?? "";
    expect(raw).toContain("Secure");
  });

  it("rejects an unknown state and does not call the token endpoint", async () => {
    const { app, idp } = setup();
    const res = await app.request("/auth/callback?code=abc&state=forged");
    expect(res.status).toBe(400);
    expect(idp.tokenRequests).toHaveLength(0);
  });

  it("rejects a replayed state", async () => {
    const { app, idp } = setup();
    const { state } = await startLogin(app, idp);
    expect((await app.request(`/auth/callback?code=abc&state=${state}`)).status).toBe(302);
    expect((await app.request(`/auth/callback?code=abc&state=${state}`)).status).toBe(400);
  });

  it("rejects a missing code", async () => {
    const { app, idp } = setup();
    const { state } = await startLogin(app, idp);
    expect((await app.request(`/auth/callback?state=${state}`)).status).toBe(400);
  });

  it("reports an IdP error from the redirect without a session", async () => {
    const { app, idp } = setup();
    const { state } = await startLogin(app, idp);
    const res = await app.request(`/auth/callback?error=access_denied&state=${state}`);
    expect(res.status).toBe(400);
    expect(cookieFrom(res)).toBeUndefined();
  });

  it("returns 502 when the token endpoint refuses the code, with no session", async () => {
    const { app, idp } = setup();
    const { state } = await startLogin(app, idp);
    idp.failToken = true;
    const res = await app.request(`/auth/callback?code=abc&state=${state}`);
    expect(res.status).toBe(502);
    expect(cookieFrom(res)).toBeUndefined();
  });

  it("rejects an ID token for another audience or issuer", async () => {
    for (const claims of [
      { sub: "alice", iss: config.issuer, aud: "someone-else" },
      { sub: "alice", iss: "http://evil.test", aud: config.clientId },
    ]) {
      const { app, idp } = setup();
      idp.nextTokens = { ...idp.nextTokens, id_token: idToken(claims) };
      const { state } = await startLogin(app, idp);
      const res = await app.request(`/auth/callback?code=abc&state=${state}`);
      expect(res.status).toBe(502);
      expect(cookieFrom(res)).toBeUndefined();
    }
  });

  it("issues a new session id on login and destroys the one the browser sent (fixation)", async () => {
    const { app, idp, store } = setup();
    const old = store.create({ sub: "mallory", tokens: { accessToken: "x", expiresAt: 1 } });
    const { state } = await startLogin(app, idp);
    const res = await app.request(`/auth/callback?code=abc&state=${state}`, {
      headers: { cookie: `lab_session=${old}` },
    });
    const fresh = cookieFrom(res)?.split("=")[1];
    expect(fresh).toBeDefined();
    expect(fresh).not.toBe(old);
    expect(store.get(old)).toBeUndefined();
  });

  it("ignores an absolute or protocol-relative returnTo (no open redirect)", async () => {
    for (const bad of ["http://evil.test/", "//evil.test/", "/\\evil.test"]) {
      const { app, idp } = setup();
      const { state } = await startLogin(app, idp, `?returnTo=${encodeURIComponent(bad)}`);
      const res = await app.request(`/auth/callback?code=abc&state=${state}`);
      expect(res.headers.get("location")).toBe("/");
    }
  });
});

describe("POST /auth/logout", () => {
  async function signedIn() {
    const s = setup();
    const { state } = await startLogin(s.app, s.idp);
    const res = await s.app.request(`/auth/callback?code=abc&state=${state}`);
    const cookie = cookieFrom(res) ?? "";
    return { ...s, cookie, id: cookie.split("=")[1] ?? "" };
  }

  it("destroys the session and clears the cookie", async () => {
    const { app, store, cookie, id } = await signedIn();
    const res = await app.request("/auth/logout", {
      method: "POST",
      headers: { cookie, "x-requested-with": "lab" },
    });
    expect(res.status).toBe(204);
    expect(store.get(id)).toBeUndefined();
    const cleared = res.headers.getSetCookie().find((c) => c.startsWith("lab_session=")) ?? "";
    expect(cleared).toMatch(/Max-Age=0|Expires=/);
  });

  it("refuses a logout without the CSRF header and keeps the session", async () => {
    const { app, store, cookie, id } = await signedIn();
    const res = await app.request("/auth/logout", { method: "POST", headers: { cookie } });
    expect(res.status).toBe(403);
    expect(store.get(id)).toBeDefined();
  });

  it("does not log out on GET", async () => {
    const { app, store, cookie, id } = await signedIn();
    const res = await app.request("/auth/logout", {
      headers: { cookie, "x-requested-with": "lab" },
    });
    expect(res.status).toBe(404);
    expect(store.get(id)).toBeDefined();
  });
});
