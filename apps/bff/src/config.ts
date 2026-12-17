import type { Config } from "./app.ts";

export interface Loaded {
  config: Config;
  port: number;
}

// The address the browser uses, and the one Keycloak knows (redirect URIs in
// infra/keycloak/lab-realm.json). Since Lab 05 that is the web app, which proxies /auth and
// /api to this server. To reach the BFF directly set LAB_BFF_PUBLIC_URL=http://127.0.0.1:47104
// (also registered). Changing the listening port alone changes neither.
const DEFAULT_PUBLIC_URL = "http://127.0.0.1:47105";

/**
 * Settings come from the environment. The defaults match the local stack and the registered
 * ports in infra/ports.env, so `just bff-dev` works with nothing set. The client secret default
 * is the throwaway dev secret from infra/keycloak/lab-realm.json; real deployments set
 * LAB_BFF_CLIENT_SECRET from a secret store and never rely on it.
 */
export function loadConfig(env: Record<string, string | undefined>): Loaded {
  const port = Number(env.LAB_BFF_PORT ?? "47104");
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error(`LAB_BFF_PORT must be a port number, got "${env.LAB_BFF_PORT}"`);
  }
  const issuer = env.LAB_OIDC_ISSUER ?? "http://127.0.0.1:47103/realms/lab";
  const publicUrl = (env.LAB_BFF_PUBLIC_URL ?? DEFAULT_PUBLIC_URL).replace(/\/$/, "");
  return {
    port,
    config: {
      issuer,
      authorizationEndpoint: `${issuer}/protocol/openid-connect/auth`,
      tokenEndpoint: `${issuer}/protocol/openid-connect/token`,
      clientId: "lab-bff",
      clientSecret: env.LAB_BFF_CLIENT_SECRET ?? "lab-bff-dev-secret",
      redirectUri: `${publicUrl}/auth/callback`,
      apiBaseUrl: (env.LAB_API_URL ?? "http://127.0.0.1:47101").replace(/\/$/, ""),
      cookieSecure: env.LAB_BFF_COOKIE_SECURE === "1",
      sessionTtlMs: 8 * 60 * 60 * 1000,
    },
  };
}
