import type { Config } from "../src/app.ts";
import { challengeFor } from "../src/pkce.ts";
import { SessionStore } from "../src/session.ts";

export const config: Config = {
  issuer: "http://idp.test/realms/lab",
  authorizationEndpoint: "http://idp.test/realms/lab/protocol/openid-connect/auth",
  tokenEndpoint: "http://idp.test/realms/lab/protocol/openid-connect/token",
  clientId: "lab-bff",
  clientSecret: "lab-bff-dev-secret",
  redirectUri: "http://127.0.0.1:47104/auth/callback",
  apiBaseUrl: "http://api.test",
  cookieSecure: false,
  sessionTtlMs: 60_000,
};

function b64(obj: unknown): string {
  return Buffer.from(JSON.stringify(obj)).toString("base64url");
}

/** An unsigned JWT-shaped string. The BFF reads claims from it; the IdP is trusted over TLS. */
export function idToken(claims: Record<string, unknown>): string {
  return `${b64({ alg: "none" })}.${b64(claims)}.`;
}

export interface FakeIdp {
  fetch: typeof fetch;
  tokenRequests: URLSearchParams[];
  /** What the next token call returns. */
  nextTokens: Record<string, unknown>;
  /** Set by the test from the authorize redirect, checked at the token endpoint. */
  expectedChallenge?: string;
  failToken?: boolean;
}

export function fakeIdp(): FakeIdp {
  const idp: FakeIdp = {
    tokenRequests: [],
    nextTokens: {
      access_token: "access-1",
      refresh_token: "refresh-1",
      expires_in: 300,
      id_token: idToken({ sub: "alice", iss: config.issuer, aud: config.clientId }),
    },
    fetch: async (input, init) => {
      const url = typeof input === "string" ? input : (input as Request).url;
      if (url !== config.tokenEndpoint) return new Response(`unexpected ${url}`, { status: 500 });
      const form = new URLSearchParams(String(init?.body));
      idp.tokenRequests.push(form);
      if (idp.failToken) return Response.json({ error: "invalid_grant" }, { status: 400 });
      if (form.get("grant_type") === "authorization_code") {
        const verifier = form.get("code_verifier") ?? "";
        if (idp.expectedChallenge && challengeFor(verifier) !== idp.expectedChallenge) {
          return Response.json(
            { error: "invalid_grant", error_description: "PKCE" },
            { status: 400 },
          );
        }
      }
      return Response.json(idp.nextTokens);
    },
  };
  return idp;
}

export function newStore(now?: () => number): SessionStore {
  return new SessionStore({ ttlMs: config.sessionTtlMs, now });
}

export function cookieFrom(res: Response): string | undefined {
  const raw = res.headers.getSetCookie().find((c) => c.startsWith("lab_session="));
  return raw?.split(";")[0];
}
