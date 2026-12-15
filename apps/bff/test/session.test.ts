import { describe, expect, it } from "vitest";
import { SessionStore } from "../src/session.ts";

const tokens = {
  accessToken: "at",
  refreshToken: "rt",
  idToken: "it",
  expiresAt: 1_000_000,
};

function clock(start = 0) {
  let now = start;
  return {
    now: () => now,
    advance: (ms: number) => {
      now += ms;
    },
  };
}

describe("SessionStore", () => {
  it("creates a session with an unguessable id and returns it by id", () => {
    const store = new SessionStore({ ttlMs: 1000 });
    const id = store.create({ sub: "alice", tokens });
    expect(id).toMatch(/^[A-Za-z0-9_-]{43,}$/);
    expect(store.get(id)?.sub).toBe("alice");
    expect(store.get("nope")).toBeUndefined();
  });

  it("expires a session after its time to live", () => {
    const c = clock();
    const store = new SessionStore({ ttlMs: 1000, now: c.now });
    const id = store.create({ sub: "alice", tokens });
    c.advance(999);
    expect(store.get(id)).toBeDefined();
    c.advance(2);
    expect(store.get(id)).toBeUndefined();
  });

  it("forgets a destroyed session", () => {
    const store = new SessionStore({ ttlMs: 1000 });
    const id = store.create({ sub: "alice", tokens });
    store.destroy(id);
    expect(store.get(id)).toBeUndefined();
  });

  it("updates tokens in place without changing the session id", () => {
    const store = new SessionStore({ ttlMs: 1000 });
    const id = store.create({ sub: "alice", tokens });
    store.setTokens(id, { ...tokens, accessToken: "at2" });
    expect(store.get(id)?.tokens.accessToken).toBe("at2");
  });

  it("holds login attempts once: state is consumed on first use", () => {
    const store = new SessionStore({ ttlMs: 1000 });
    store.putPending("state1", { verifier: "v", returnTo: "/" });
    expect(store.takePending("state1")).toEqual({ verifier: "v", returnTo: "/" });
    expect(store.takePending("state1")).toBeUndefined();
  });

  it("drops stale login attempts", () => {
    const c = clock();
    const store = new SessionStore({ ttlMs: 1000, pendingTtlMs: 500, now: c.now });
    store.putPending("s", { verifier: "v", returnTo: "/" });
    c.advance(501);
    expect(store.takePending("s")).toBeUndefined();
  });
});
