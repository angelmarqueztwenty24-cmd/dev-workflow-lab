import { Hono } from "hono";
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

export function createApp(deps: Deps): Hono {
  const { config, store } = deps;
  const app = new Hono();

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
    const tokens = toTokens(body, Date.now());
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

  return app;
}
