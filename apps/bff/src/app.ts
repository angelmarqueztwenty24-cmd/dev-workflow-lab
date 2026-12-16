import { type Context, Hono } from "hono";
import { deleteCookie, getCookie, setCookie } from "hono/cookie";
import { challengeFor, newVerifier, randomToken } from "./pkce.ts";
import type { SessionStore, Tokens } from "./session.ts";

export interface Config {
  issuer: string;
  authorizationEndpoint: string;
  tokenEndpoint: string;
  clientId: string;
  clientSecret: string;
  redirectUri: string;
  apiBaseUrl: string;
  cookieSecure: boolean;
  sessionTtlMs: number;
}

export interface Deps {
  config: Config;
  store: SessionStore;
  /** Injected so tests run against fake servers with no network. */
  fetch: typeof fetch;
  now?: () => number;
}

export const COOKIE = "lab_session";
/** A cross-site form or image cannot set a custom header, so its presence proves a script
 * from our own origin made the request (the browser enforces CORS for custom headers). */
export const CSRF_HEADER = "x-requested-with";

/** Only same-site relative paths. Rejects "http://x", "//x" and "/\\x". */
function safeReturnTo(value: string | undefined): string {
  if (value?.startsWith("/") && !value.startsWith("//") && !value.startsWith("/\\")) return value;
  return "/";
}

function claimsOf(idToken: string | undefined): Record<string, unknown> | undefined {
  const part = idToken?.split(".")[1];
  if (!part) return undefined;
  try {
    return JSON.parse(Buffer.from(part, "base64url").toString("utf8"));
  } catch {
    return undefined;
  }
}

function audienceMatches(aud: unknown, clientId: string): boolean {
  return Array.isArray(aud) ? aud.includes(clientId) : aud === clientId;
}

export function toTokens(body: Record<string, unknown>, now: number): Tokens | undefined {
  if (typeof body.access_token !== "string") return undefined;
  const expiresIn = typeof body.expires_in === "number" ? body.expires_in : 60;
  return {
    accessToken: body.access_token,
    refreshToken: typeof body.refresh_token === "string" ? body.refresh_token : undefined,
    idToken: typeof body.id_token === "string" ? body.id_token : undefined,
    expiresAt: now + expiresIn * 1000,
  };
}

/** Refresh when fewer than this many milliseconds are left on the access token. */
const REFRESH_SKEW_MS = 30_000;

/**
 * What the browser may reach through /api. Ids are letters, digits, "_" and "-" only, so an
 * encoded slash or dot segment can never change which upstream path is called.
 */
const ALLOWED = /^\/(documents(\/[0-9A-Za-z_-]+)?|provenance|me)$/;
const SAFE_METHODS = new Set(["GET", "HEAD"]);
const FORWARD_REQUEST_HEADERS = [
  "accept",
  "accept-language",
  "content-type",
  "if-match",
  "if-none-match",
];
const DROP_RESPONSE_HEADERS = [
  "set-cookie",
  "content-encoding",
  "content-length",
  "transfer-encoding",
  "connection",
];

export function createApp(deps: Deps): Hono {
  const { config, store } = deps;
  const now = deps.now ?? Date.now;
  const app = new Hono();
  const refreshing = new Map<string, Promise<string | undefined>>();

  /** Returns a usable access token, refreshing first if it is about to expire. */
  async function accessTokenFor(id: string): Promise<string | undefined> {
    const session = store.get(id);
    if (!session) return undefined;
    if (session.tokens.expiresAt - now() > REFRESH_SKEW_MS) return session.tokens.accessToken;
    // One refresh per session at a time: refresh tokens may rotate, so a second parallel use
    // of the old one could be rejected and log the user out.
    let inflight = refreshing.get(id);
    if (!inflight) {
      inflight = refresh(id).finally(() => refreshing.delete(id));
      refreshing.set(id, inflight);
    }
    return inflight;
  }

  async function refresh(id: string): Promise<string | undefined> {
    const session = store.get(id);
    const refreshToken = session?.tokens.refreshToken;
    if (!session || !refreshToken) {
      store.destroy(id);
      return undefined;
    }
    const res = await deps
      .fetch(config.tokenEndpoint, {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({
          grant_type: "refresh_token",
          refresh_token: refreshToken,
          client_id: config.clientId,
          client_secret: config.clientSecret,
        }),
      })
      .catch(() => undefined);
    const tokens = res?.ok
      ? toTokens((await res.json()) as Record<string, unknown>, now())
      : undefined;
    if (!tokens) {
      store.destroy(id);
      return undefined;
    }
    store.setTokens(id, {
      ...tokens,
      refreshToken: tokens.refreshToken ?? refreshToken,
      idToken: session.tokens.idToken,
    });
    return tokens.accessToken;
  }

  async function callApi(
    c: Context,
    path: string,
    method: string,
    body?: string,
  ): Promise<Response> {
    const id = getCookie(c, COOKIE);
    const token = id ? await accessTokenFor(id) : undefined;
    if (!token) return c.text("Not signed in", 401);

    const headers = new Headers();
    for (const name of FORWARD_REQUEST_HEADERS) {
      const value = c.req.header(name);
      if (value) headers.set(name, value);
    }
    headers.set("authorization", `Bearer ${token}`);
    const upstream = await deps.fetch(`${config.apiBaseUrl}${path}`, { method, headers, body });
    const out = new Headers(upstream.headers);
    for (const name of DROP_RESPONSE_HEADERS) out.delete(name);
    return new Response(upstream.body, { status: upstream.status, headers: out });
  }

  const cookieOptions = {
    httpOnly: true,
    sameSite: "Lax" as const,
    path: "/",
    secure: config.cookieSecure,
    maxAge: Math.floor(config.sessionTtlMs / 1000),
  };

  app.get("/auth/login", (c) => {
    const state = randomToken();
    const verifier = newVerifier();
    store.putPending(state, { verifier, returnTo: safeReturnTo(c.req.query("returnTo")) });
    const url = new URL(config.authorizationEndpoint);
    url.search = new URLSearchParams({
      response_type: "code",
      client_id: config.clientId,
      redirect_uri: config.redirectUri,
      scope: "openid",
      state,
      code_challenge: challengeFor(verifier),
      code_challenge_method: "S256",
    }).toString();
    return c.redirect(url.toString(), 302);
  });

  app.get("/auth/callback", async (c) => {
    const state = c.req.query("state") ?? "";
    // Consumed first, even on an error, so a state can never be tried twice.
    const pending = store.takePending(state);
    if (!pending) return c.text("Unknown or expired login attempt", 400);
    const code = c.req.query("code");
    if (c.req.query("error") || !code) return c.text("Login was not completed", 400);

    const res = await deps
      .fetch(config.tokenEndpoint, {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded" },
        body: new URLSearchParams({
          grant_type: "authorization_code",
          code,
          redirect_uri: config.redirectUri,
          client_id: config.clientId,
          client_secret: config.clientSecret,
          code_verifier: pending.verifier,
        }),
      })
      .catch(() => undefined);
    if (!res?.ok) return c.text("The identity provider refused the login", 502);

    const body = (await res.json()) as Record<string, unknown>;
    const tokens = toTokens(body, now());
    const claims = claimsOf(tokens?.idToken);
    if (
      !tokens ||
      !claims ||
      typeof claims.sub !== "string" ||
      claims.iss !== config.issuer ||
      !audienceMatches(claims.aud, config.clientId)
    ) {
      return c.text("The identity provider sent an unusable token", 502);
    }

    // Session fixation: never reuse an id the browser brought along.
    const previous = getCookie(c, COOKIE);
    if (previous) store.destroy(previous);
    const id = store.create({ sub: claims.sub, tokens });
    setCookie(c, COOKIE, id, cookieOptions);
    return c.redirect(pending.returnTo, 302);
  });

  app.post("/auth/logout", (c) => {
    if (!c.req.header(CSRF_HEADER)) return c.text("Missing CSRF header", 403);
    const id = getCookie(c, COOKIE);
    if (id) store.destroy(id);
    deleteCookie(c, COOKIE, { path: "/", secure: config.cookieSecure });
    return c.body(null, 204);
  });

  app.get("/auth/me", (c) => callApi(c, "/me", "GET"));

  app.all("/api/*", async (c) => {
    const path = c.req.path.slice("/api".length);
    if (!ALLOWED.test(path)) return c.text("Not found", 404);
    const method = c.req.method;
    if (!SAFE_METHODS.has(method) && !c.req.header(CSRF_HEADER)) {
      return c.text("Missing CSRF header", 403);
    }
    const search = new URL(c.req.url).search;
    const body = SAFE_METHODS.has(method) ? undefined : await c.req.text();
    return callApi(c, `${path}${search}`, method, body);
  });

  return app;
}
